"""Small-count protection, enforced where the query is executed.

For accounts that may only see aggregates, a result row is released only when at least `minimum` distinct
customers contributed to it. The server does not trust the model for this: it rewrites the statement so that
every aggregation also counts distinct customers, runs the rewritten statement, drops rows below the threshold
and removes the helper column. A statement whose customer count cannot be established is refused.

How the count is carried through a statement:
  * a row-level scope over customer data exposes the customer key as a hidden column (GUARD_CK);
  * an aggregating scope turns it into COUNT(DISTINCT key), exposed as a hidden column (GUARD_K);
  * outer scopes pass these on, so the outermost result has GUARD_K (an aggregate) or GUARD_CK (customer-level rows).
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from ..errors import PolicyError, QueryRejected
from ..messages import Messages
from .base import Policy, Query, with_notice
from .masks import compile_patterns, without_identifiers

GUARD_K = "sc_guard_k"
GUARD_CK = "sc_guard_ck"
DIALECT = "hive"


def _has_subtotals(sql: str) -> bool:
    try:
        root = sqlglot.parse_one(sql, read=DIALECT)
    except Exception:
        return True
    if any(root.find(kind) is not None for kind in (exp.Rollup, exp.Cube, exp.GroupingSets)):
        return True
    return any(group.args.get(name) for group in root.find_all(exp.Group) for name in ("rollup", "cube", "grouping_sets", "totals"))


class Unverifiable(Exception):
    """The customer count behind the result cannot be established; the statement must not run."""


@dataclass
class Schema:
    customer_key: str                                        # the column that says whom a row is about
    direct: set[str] = field(default_factory=set)            # tables that have the customer key column
    paths: dict[str, list[list[str]]] = field(default_factory=dict)  # table -> [[next_table, join_column], ...] ending at a direct table
    safe: set[str] = field(default_factory=set)              # tables without customer data

    @classmethod
    def from_dict(cls, raw: dict) -> "Schema":
        """`key` names the column that says whom a row is about (a customer number). It differs from site to site,
        so there is no default. `customer_key` is read as the same thing."""
        if not isinstance(raw, dict):
            raise ValueError("the schema must be an object")
        key = raw.get("key") or raw.get("customer_key")
        if not key:
            raise ValueError('the schema needs "key": the column that says whom a row is about')
        return cls(customer_key=str(key).lower(), direct={t.lower() for t in raw.get("direct", [])},
                   paths={k.lower(): v for k, v in raw.get("paths", {}).items()}, safe={t.lower() for t in raw.get("safe", [])})

    @classmethod
    def from_json(cls, text: str) -> "Schema":
        return cls.from_dict(json.loads(text))

    def kind(self, table: str) -> str:
        table = table.lower()
        if table in self.direct:
            return "direct"
        if table in self.paths:
            return "path"
        if table in self.safe:
            return "safe"
        return "unknown"


def _from(select: exp.Select):
    return select.args.get("from_") or select.args.get("from")


def _sources(select: exp.Select) -> list[exp.Expression]:
    out = []
    source = _from(select)
    if source is not None:
        out.append(source.this)
    for join in select.args.get("joins") or []:
        out.append(join.this)
    return out


def _col(alias: str, name: str) -> exp.Column:
    return exp.column(name, table=alias)


class Rewriter:
    def __init__(self, schema: Schema):
        self.schema = schema
        self._n = 0

    # ── public ────────────────────────────────────────────────────────────────────────────
    def rewrite(self, sql: str) -> tuple[str, str]:
        """Return (sql_to_run, status). status: 'none' (no customer data), 'k' (GUARD_K present), 'ck' (customer-level rows)."""
        try:
            root = sqlglot.parse_one(sql, read=DIALECT)
        except Exception as exc:
            raise Unverifiable(f"cannot parse: {exc}") from exc
        if not isinstance(root, exp.Query):
            raise Unverifiable(f"unsupported statement: {type(root).__name__}")
        env: dict[str, str] = {}
        for cte in root.ctes:
            env[cte.alias.lower()] = self._query(cte.this, env)
        status = self._query(root, env)
        if status == "none":
            return sql, "none"
        return root.sql(dialect=DIALECT), status

    # ── internals ─────────────────────────────────────────────────────────────────────────
    def _touches_customer_data(self, node: exp.Expression, env: dict[str, str]) -> bool:
        for table in node.find_all(exp.Table):
            name = table.name.lower()
            if not table.db and name in env:
                if env[name] != "none":
                    return True
            elif self.schema.kind(name) != "safe":
                return True
        return False

    def _query(self, node: exp.Expression, env: dict[str, str]) -> str:
        if isinstance(node, exp.Subquery):
            return self._query(node.this, env)
        if isinstance(node, exp.Select):
            return self._select(node, env)
        # UNION and other set operations: allowed only when no customer data is involved
        if self._touches_customer_data(node, env):
            raise Unverifiable(f"{type(node).__name__} over customer data")
        return "none"

    def _alias(self) -> str:
        self._n += 1
        return f"sc_j{self._n}"

    def _base_key(self, select: exp.Select, table: exp.Table) -> exp.Column:
        """A column expression holding the customer key for rows of `table`, adding key-preserving joins when needed."""
        name = table.name.lower()
        alias = table.alias_or_name
        if self.schema.kind(name) == "direct":
            return _col(alias, self.schema.customer_key)
        current = alias
        for next_table, join_column in self.schema.paths[name]:
            new_alias = self._alias()
            target = exp.table_(next_table, db=table.db or None, alias=new_alias)
            condition = exp.EQ(this=_col(current, join_column), expression=_col(new_alias, join_column))
            select.join(target, on=condition, join_type="LEFT", copy=False)
            current = new_alias
        return _col(current, self.schema.customer_key)

    def _grouped_by_customer(self, select: exp.Select) -> bool:
        group = select.args.get("group")
        if group is None:
            return False
        named = {e.alias.lower(): e.this for e in select.expressions if isinstance(e, exp.Alias)}
        for expression in group.expressions:
            if isinstance(expression, exp.Column) and not expression.table and expression.name.lower() in named:
                expression = named[expression.name.lower()]
            if isinstance(expression, exp.Column) and expression.name.lower() == self.schema.customer_key:
                return True
        return False

    @staticmethod
    def _nothing(node) -> bool:
        """The value a conditional gives to rows that are left out of the figure: NULL, 0 or no value at all."""
        if node is None or isinstance(node, exp.Null):
            return True
        return isinstance(node, exp.Literal) and not node.is_string and float(node.this or 0) == 0

    def _conditions(self, select: exp.Select) -> list[exp.Expression]:
        """The conditions that narrow the aggregates of this scope to part of each group, one per distinct condition."""
        found: dict[str, exp.Expression] = {}
        for expression in select.expressions:
            for agg in expression.find_all(exp.AggFunc):
                if agg.parent_select is not select or agg.find_ancestor(exp.Window) is not None:
                    continue
                for node in agg.find_all(exp.Case, exp.If):
                    if isinstance(node, exp.Case):
                        if not self._nothing(node.args.get("default")):
                            continue  # every row contributes something
                        subject = node.this
                        parts = [(exp.EQ(this=subject.copy(), expression=i.this.copy()) if subject is not None else i.this.copy())
                                 for i in node.args.get("ifs") or [] if not self._nothing(i.args.get("true"))]
                    elif isinstance(node.parent, exp.Case):
                        continue  # a WHEN branch, handled with its CASE
                    else:
                        if not self._nothing(node.args.get("false")) or self._nothing(node.args.get("true")):
                            continue
                        parts = [node.this.copy()]
                    if not parts:
                        continue
                    condition = parts[0]
                    for part in parts[1:]:
                        condition = exp.Or(this=exp.paren(condition) if not isinstance(condition, exp.Paren) else condition,
                                           expression=exp.paren(part))
                    found.setdefault(condition.sql(dialect=DIALECT), condition)
        return list(found.values())

    def _select(self, select: exp.Select, env: dict[str, str]) -> str:
        ck_sources: list[exp.Expression] = []   # expressions giving a row-level customer key
        k_sources: list[exp.Expression] = []    # expressions giving an aggregated customer count
        base_tables: list[exp.Table] = []
        for source in _sources(select):
            if isinstance(source, exp.Table):
                name = source.name.lower()
                if not source.db and name in env:
                    status = env[name]
                    if status == "ck":
                        ck_sources.append(_col(source.alias_or_name, GUARD_CK))
                    elif status == "k":
                        k_sources.append(_col(source.alias_or_name, GUARD_K))
                    continue
                kind = self.schema.kind(name)
                if kind == "unknown":
                    raise Unverifiable(f"table {name} is not registered for small-count protection")
                if kind != "safe":
                    base_tables.append(source)
            elif isinstance(source, exp.Subquery):
                status = self._query(source, env)
                if status != "none" and not source.alias:
                    raise Unverifiable("derived table without alias")
                if status == "ck":
                    ck_sources.append(_col(source.alias, GUARD_CK))
                elif status == "k":
                    k_sources.append(_col(source.alias, GUARD_K))
            elif self._touches_customer_data(source, env):
                raise Unverifiable(f"unsupported source {type(source).__name__}")

        # scalar subqueries in the select list cannot carry a customer count
        for expression in select.expressions:
            for nested in expression.find_all(exp.Select):
                if nested is not select and self._touches_customer_data(nested, env):
                    raise Unverifiable("subquery over customer data in the select list")

        if not (base_tables or ck_sources or k_sources):
            return "none"

        has_star = any(isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))
                       for e in select.expressions)
        if select.args.get("distinct"):
            if has_star:
                raise Unverifiable("SELECT DISTINCT * over customer data")
            select.set("distinct", None)
            select.group_by(*[(e.this if isinstance(e, exp.Alias) else e).copy() for e in select.expressions], copy=False)

        aggregating = bool(select.args.get("group")) or any(
            agg.parent_select is select and agg.find_ancestor(exp.Window) is None
            for e in select.expressions for agg in e.find_all(exp.AggFunc))

        # prefer the table closest to the customer key, so that as few joins as possible are added
        base_tables.sort(key=lambda t: len(self.schema.paths.get(t.name.lower(), [])))
        if base_tables:
            chosen = base_tables[0]
            if len(_sources(select)) == 1 and self.schema.kind(chosen.name) == "path":
                # joins are about to be added: pin unqualified columns to the only table they can belong to
                aliases = {e.alias.lower() for e in select.expressions if isinstance(e, exp.Alias)}
                for column in select.find_all(exp.Column):
                    if column.name.lower() in aliases and column.find_ancestor(exp.Group, exp.Order, exp.Having) is not None:
                        continue  # GROUP BY / ORDER BY / HAVING may refer to a select alias
                    if not column.table and column.parent_select is select and not isinstance(column.this, exp.Star):
                        column.set("table", exp.to_identifier(chosen.alias_or_name))
            ck_sources.insert(0, self._base_key(select, chosen))

        if aggregating:
            if ck_sources and self._grouped_by_customer(select):
                # one row per customer (a total per customer, to be filtered or counted outside): still customer-level rows.
                # MAX is the key itself within its own group, and never counts more customers than there are.
                select.select(exp.alias_(exp.Max(this=ck_sources[0]), GUARD_CK), copy=False)
                return "ck"
            if ck_sources:
                count = exp.Count(this=exp.Distinct(expressions=[ck_sources[0]]))
                # a figure taken over part of the group (SUM(CASE WHEN ...), COUNT(DISTINCT CASE WHEN ...)) describes
                # only the customers that meet its condition: the row is released on the smallest of those counts
                # (no customer at all under a condition leaves the figure empty, which tells nothing about a few customers)
                narrowed = [exp.Coalesce(this=exp.Nullif(
                                this=exp.Count(this=exp.Distinct(expressions=[exp.Case(ifs=[exp.If(this=c, true=ck_sources[0].copy())])])),
                                expression=exp.Literal.number(0)), expressions=[count.copy()])
                            for c in self._conditions(select)]
                if narrowed:
                    count = exp.Least(this=count, expressions=narrowed)
            else:
                parts = [exp.Max(this=k) for k in k_sources]
                count = parts[0] if len(parts) == 1 else exp.Least(this=parts[0], expressions=parts[1:])
            select.select(exp.alias_(count, GUARD_K), copy=False)
            return "k"

        if has_star and (len(ck_sources) > (1 if base_tables else 0) or k_sources):
            # the star already carries a child's hidden column
            return "ck" if len(ck_sources) > (1 if base_tables else 0) else "k"
        if ck_sources:
            select.select(exp.alias_(ck_sources[0], GUARD_CK), copy=False)
            return "ck"
        value = k_sources[0] if len(k_sources) == 1 else exp.Least(this=k_sources[0], expressions=k_sources[1:])
        select.select(exp.alias_(value, GUARD_K), copy=False)
        return "k"


def shape_of(sql: str) -> str:
    """The statement with filters and literal values removed: two statements that differ only in filters share a shape."""
    try:
        root = sqlglot.parse_one(sql, read=DIALECT)
    except Exception:
        return sql
    for where in list(root.find_all(exp.Where)):
        where.pop()
    for having in list(root.find_all(exp.Having)):
        having.pop()
    for literal in list(root.find_all(exp.Literal)):
        literal.replace(exp.Placeholder())
    return root.sql(dialect=DIALECT)


def tables_of(sql: str) -> frozenset:
    """Names of the tables a statement reads (not the names of its own WITH queries)."""
    try:
        root = sqlglot.parse_one(sql, read=DIALECT)
    except Exception:
        return frozenset()
    own = {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE)}
    return frozenset(t.name.lower() for t in root.find_all(exp.Table)) - own


def _literal(node: exp.Expression):
    """The constant a condition compares with (through a cast or a DATE keyword), or None when it is not a constant."""
    if node is None or node.find(exp.Column) is not None:
        return None
    literal = node if isinstance(node, exp.Literal) else node.find(exp.Literal)
    if literal is None:
        return None
    return float(literal.this) if literal.is_number else str(literal.this)


def bounds_of(sql: str) -> dict:
    """For each column the statement compares with constants: the lowest and highest value its conditions allow."""
    try:
        root = sqlglot.parse_one(sql, read=DIALECT)
    except Exception:
        return {}
    found: dict[str, list] = {}

    def note(column, low, high):
        if not isinstance(column, exp.Column) or (low is None and high is None):
            return
        slot = found.setdefault(column.sql(dialect=DIALECT).lower(), [None, None])
        try:
            if low is not None:
                slot[0] = low if slot[0] is None else max(slot[0], low)
            if high is not None:
                slot[1] = high if slot[1] is None else min(slot[1], high)
        except TypeError:
            slot[0] = slot[1] = None
    for holder in root.find_all(exp.Where, exp.Having, exp.Join):
        condition = holder.args.get("on") if isinstance(holder, exp.Join) else holder.this
        if condition is None:
            continue
        for part in (condition.flatten() if isinstance(condition, exp.And) else [condition]):
            if isinstance(part, exp.EQ):
                note(part.this, _literal(part.expression), _literal(part.expression))
            elif isinstance(part, (exp.GTE, exp.GT)):
                note(part.this, _literal(part.expression), None)
            elif isinstance(part, (exp.LTE, exp.LT)):
                note(part.this, None, _literal(part.expression))
            elif isinstance(part, exp.Between):
                note(part.this, _literal(part.args.get("low")), _literal(part.args.get("high")))
    return {column: tuple(slot) for column, slot in found.items()}


def separate_slices(one: dict, other: dict) -> bool:
    """True when two statements of the same shape read rows that cannot overlap: some column is held to ranges that do
    not meet (another month, another date, another code). Setting such results against each other gives the change
    between two slices, not the value of the few customers by which their counts differ."""
    for column, (low, high) in one.items():
        if column not in other:
            continue
        other_low, other_high = other[column]
        try:
            if (high is not None and other_low is not None and high < other_low) or \
               (other_high is not None and low is not None and other_high < low):
                return True
        except TypeError:
            continue
    return False


class SmallCountGuard:
    def __init__(self, schema: Schema, users: list[str], minimum: int = 5, history_seconds: int = 3600,
                 messages: Messages | None = None):
        self.messages = messages or Messages()
        self.schema = schema
        self.users = set(users)
        self.minimum = minimum
        self.history_seconds = history_seconds
        self._history: dict[str, list[tuple[float, str, dict]]] = {}
        self._lock = threading.Lock()

    def applies_to(self, user: str) -> bool:
        return user in self.users

    def prepare(self, sql: str) -> tuple[str, str]:
        out, status = Rewriter(self.schema).rewrite(sql)
        if status != "none" and _has_subtotals(sql):
            # subtotal rows next to their groups: a withheld group is the subtotal minus the groups that are shown
            raise Unverifiable("ROLLUP, CUBE or GROUPING SETS over customer data")
        return out, status

    def _shares_a_whole(self, sql: str) -> bool:
        """The statement can put a figure for the whole beside each group: a window function, or a second aggregation
        (a total, a denominator) combined with the grouped one. Per-customer totals are not such a second aggregation."""
        try:
            root = sqlglot.parse_one(sql, read=DIALECT)
        except Exception:
            return True
        if root.find(exp.Window) is not None:
            return True
        aggregations = 0
        for select in root.find_all(exp.Select):
            if select.find_ancestor(exp.Where, exp.Having) is not None:
                continue  # a condition on rows (the earliest date of a customer, an existence test) adds no figure to the result
            group = select.args.get("group")
            if group is not None and any(isinstance(e, exp.Column) and e.name.lower() == self.schema.customer_key for e in group.expressions):
                continue
            if group is not None or any(a.parent_select is select for e in select.expressions for a in e.find_all(exp.AggFunc)):
                aggregations += 1
        return aggregations > 1

    def _difference_attack(self, user: str, shape: str, counts: dict, hidden: int = 0, tables: frozenset = frozenset(),
                           bounds: dict | None = None) -> bool:
        """True when this result, set against one released to the same account earlier, isolates fewer than `minimum` customers.

        Two ways: the same statement with other filters whose counts differ by less than the threshold (unless the
        two read separate slices: see separate_slices), and a whole
        against its parts, in either order (the groups of a table that had rows withheld, and a single figure covering them).
        A whole and its parts count the same customers, so the pair is compared only when the single figure reads no table
        the grouped statement does not read; figures about other data are unrelated however close the counts are."""
        now = time.monotonic()
        total = sum(counts.values())
        with self._lock:
            history = [h for h in self._history.get(user, []) if h[0] > now - self.history_seconds][-100:]
            hit = False
            for _, old_shape, old_counts, old_hidden, old_tables, old_bounds in history:
                if old_shape == shape:
                    if separate_slices(bounds or {}, old_bounds or {}):
                        continue
                    for key, k in counts.items():
                        old = old_counts.get(key)
                        if old is not None and 0 < abs(k - old) < self.minimum:
                            hit = True
                    continue
                old_total = sum(old_counts.values())
                if old_hidden and len(old_counts) > 1 and len(counts) == 1 and tables <= old_tables and any(0 < k - old_total < self.minimum for k in counts.values()):
                    hit = True   # a figure for the whole, after its parts were shown with some withheld
                if hidden and len(counts) > 1 and len(old_counts) == 1 and old_tables <= tables and any(0 < k - total < self.minimum for k in old_counts.values()):
                    hit = True   # the parts with some withheld, after a figure for the whole
            if not hit:
                history.append((now, shape, counts, hidden, tables, bounds or {}))
            self._history[user] = history
            return hit

    def release(self, user: str, original_sql: str, status: str, result: dict, session: str = "") -> dict:
        """Apply the threshold to an executed (rewritten) result and strip the helper columns.

        `session` is the session the query belongs to, when the client names one: a result is then set against the
        earlier results of the same account in that session. Without it, against all of the account's recent results."""
        columns = result["columns"]
        policy = {"small_count_protection": "applied", "minimum_customers": self.minimum}
        if status == "none":
            return dict(result, policy=dict(policy, outcome="no customer data in the result"))
        lowered = [c.lower() for c in columns]
        hidden = [i for i, c in enumerate(lowered) if c in (GUARD_K, GUARD_CK)]
        visible = [i for i in range(len(columns)) if i not in hidden]

        def told(base: dict, code: str, **values) -> dict:
            return with_notice(base, code, self.messages.text(code, n=self.minimum, **values))

        empty = {"columns": [columns[i] for i in visible], "rows": [], "row_count": 0, "truncated": False,
                 "duration_ms": result.get("duration_ms")}
        if status == "ck" or GUARD_K not in lowered:
            return told(dict(empty, suppressed_rows=len(result["rows"]), policy=dict(policy, outcome="blocked: customer-level rows")),
                        "small_count.detail")
        k_index = lowered.index(GUARD_K)
        kept, counts, suppressed = [], {}, 0

        def nothing(value) -> bool:
            if value is None or isinstance(value, bool):
                return value is None
            if isinstance(value, (int, float)):
                return value == 0
            try:
                return float(value) == 0
            except (TypeError, ValueError):
                return False

        def label(value) -> bool:
            if not isinstance(value, str):
                return False
            try:
                float(value)
            except ValueError:
                return True
            return False

        for row in result["rows"]:
            k = row[k_index] or 0
            if k == 0 and all(nothing(row[i]) or label(row[i]) for i in visible):
                # no customer is behind the row and it carries no figure: "none" is an answer, and tells nothing about a few
                kept.append([row[i] for i in visible])
                continue
            if k < self.minimum:
                suppressed += 1
                continue
            key = tuple(str(row[i]) for i in visible if isinstance(row[i], str))
            counts[key] = k
            kept.append([row[i] for i in visible])
        if suppressed and kept and self._shares_a_whole(original_sql):
            return told(dict(empty, suppressed_rows=len(result["rows"]),
                             policy=dict(policy, outcome="blocked: a whole or a share beside withheld groups")), "small_count.whole")
        compared_within = f"{user}\x00{session}" if session else user
        if counts and self._difference_attack(compared_within, shape_of(original_sql), counts, suppressed, tables_of(original_sql), bounds_of(original_sql)):
            return told(dict(empty, suppressed_rows=len(result["rows"]),
                             policy=dict(policy, outcome="blocked: difference with an earlier result")), "small_count.difference")
        if not kept and result["rows"] and all(not row[k_index] for row in result["rows"]):
            # no customer meets the conditions: fewer than the threshold, and not a refusal of detail
            return told(dict(empty, suppressed_rows=suppressed, policy=dict(policy, outcome="suppressed: no customers")),
                        "small_count.below_minimum")
        if not kept and result["rows"] and all((row[k_index] or 0) <= 1 for row in result["rows"]):
            return told(dict(empty, suppressed_rows=suppressed, policy=dict(policy, outcome="blocked: one customer per row")),
                        "small_count.detail")
        out = {"columns": [columns[i] for i in visible], "rows": kept, "row_count": len(kept),
               "truncated": result.get("truncated", False), "duration_ms": result.get("duration_ms"),
               "policy": dict(policy, outcome=f"released {len(kept)} rows, suppressed {suppressed}")}
        if suppressed:
            out = told(dict(out, suppressed_rows=suppressed), "small_count.suppressed", rows=suppressed)
        return out


class SmallCount(Policy):
    """Policy `small_count`: the accounts in `users` may only see aggregates, and a result row is released when at
    least `minimum` customers are behind it.

    `schema` says where the customer key is: {"key": column, "direct": [tables that have it], "paths": {table:
    [[next_table, join_column], ...]}, "safe": [tables without customer data]}. A table it does not name is refused.
    `masked_values` are the forms the database returns in place of a customer's identification: a column carrying one
    is left out of what these accounts get."""

    rewrites = True

    def __init__(self, options: dict):
        super().__init__(options)
        if not self.users:
            raise PolicyError("small_count needs users")
        if "schema" not in options:
            raise PolicyError("small_count needs schema")
        self.guard = SmallCountGuard(Schema.from_dict(options["schema"]), sorted(self.users), int(options.get("minimum", 5)))
        self.masked = compile_patterns(options.get("masked_values"))

    def use_messages(self, messages: Messages) -> None:
        super().use_messages(messages)
        self.guard.messages = messages

    def before(self, query: Query) -> None:
        asked = query.statement
        try:
            query.statement, status = self.guard.prepare(asked)
        except Unverifiable:
            raise QueryRejected(self.messages.text("small_count.unverifiable"), "small_count.unverifiable") from None
        query.notes["small_count"] = (asked, status)

    def after(self, query: Query, result: dict) -> dict:
        asked, status = query.notes["small_count"]
        return without_identifiers(self.guard.release(query.user, asked, status, result, session=query.session), self.masked,
                                   self.messages)
