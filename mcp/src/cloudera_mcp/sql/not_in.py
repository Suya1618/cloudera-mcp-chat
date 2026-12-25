"""`x NOT IN (SELECT y ...)` with an empty value among the y: the condition is then never true, and the statement
returns no rows however many there should be. Nobody writing a business question means that.

Before a statement runs, each such list is checked once: when it holds an empty value, that one list is wrapped so
the empty values are left out of it; the statement is otherwise run as written. A list without empty values, a
statement without the construct, and every form this module does not fully understand run exactly as written."""
from __future__ import annotations

from typing import Callable

import sqlglot
from sqlglot import exp

DIALECT = "hive"
ALIAS = "sc_nn"


def _output_name(select: exp.Select) -> str | None:
    """The one column the list gives, by name; None when it cannot be named or is more than one."""
    if len(select.expressions) != 1:
        return None
    item = select.expressions[0]
    if isinstance(item, exp.Star) or (isinstance(item, exp.Column) and isinstance(item.this, exp.Star)):
        return None
    name = item.alias_or_name
    return name or None


def _self_contained(select: exp.Select) -> bool:
    """The list can be run on its own: every qualified column names a table of the list itself (no outer reference)."""
    known = {t.alias_or_name.lower() for t in select.find_all(exp.Table)}
    known |= {s.alias.lower() for s in select.find_all(exp.Subquery) if s.alias}
    known |= {c.alias.lower() for c in select.find_all(exp.CTE) if c.alias}
    return all(not col.table or col.table.lower() in known for col in select.find_all(exp.Column))


def targets(statement: str) -> list[tuple[exp.Expression, exp.Select, str]]:
    """The NOT IN lists of a statement this module can handle: (the IN node, the list's SELECT, its column name)."""
    try:
        root = sqlglot.parse_one(statement, read=DIALECT)
    except Exception:
        return []
    found = []
    for node in root.find_all(exp.In):
        if not isinstance(node.parent, exp.Not):
            continue
        query = node.args.get("query")
        inner = query.this if isinstance(query, exp.Subquery) else query
        if not isinstance(inner, exp.Select):
            continue  # a value list, a UNION, or something else: left as written
        name = _output_name(inner)
        if name and _self_contained(inner):
            found.append((node, inner, name))
    return found


def guard(statement: str, has_empty: Callable[[str], bool]) -> tuple[str, list[str]]:
    """The statement to run, and the probes that found an empty value (for the record).

    `has_empty(sql)` runs a probe and says whether it returned a row; any error means "do not touch"."""
    try:
        root = sqlglot.parse_one(statement, read=DIALECT)
    except Exception:
        return statement, []
    changed: list[str] = []
    for node in list(root.find_all(exp.In)):
        if not isinstance(node.parent, exp.Not):
            continue
        query = node.args.get("query")
        inner = query.this if isinstance(query, exp.Subquery) else query
        if not isinstance(inner, exp.Select):
            continue
        name = _output_name(inner)
        if not name or not _self_contained(inner):
            continue
        listed = inner.sql(dialect=DIALECT)
        column = exp.column(name, table=ALIAS, quoted=True)
        probe = f"SELECT 1 FROM ({listed}) {ALIAS} WHERE {column.sql(dialect=DIALECT)} IS NULL LIMIT 1"
        try:
            empty = has_empty(probe)
        except Exception:
            empty = False
        if not empty:
            continue
        wrapped = sqlglot.parse_one(f"SELECT {column.sql(dialect=DIALECT)} FROM ({listed}) {ALIAS} "
                                    f"WHERE {column.sql(dialect=DIALECT)} IS NOT NULL", read=DIALECT)
        node.set("query", exp.Subquery(this=wrapped))
        changed.append(probe)
    if not changed:
        return statement, []
    return root.sql(dialect=DIALECT), changed
