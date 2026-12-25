"""An example of a policy a site writes itself. It is not part of the server: copy it next to the site's policy
file and name it there with  "use": "policies/own_customers.py:OwnCustomers".

The rule: the accounts in `users` get customer-level rows of their own customers only. It rests on how this site
masks: for a customer the account may not see in the clear, the database returns stand-in values of a known form
(`masked_values`). A row carrying such a value belongs to someone else's customer and is left out. Aggregates are not
touched: a total over the branch still counts every customer.

Options: `users`, `masked_values` (regular expressions that match a whole value), and optionally `schema` (the same
as for small_count): with it, a statement that returns customer-level rows also brings the customer key along as a
helper column, so that a row is recognised even when no identifying column was selected.
"""
from cloudera_mcp.policies import (GUARD_CK, GUARD_K, Policy, PolicyError, Query, Schema, SmallCountGuard, Unverifiable,
                                   compile_patterns, is_masked, with_notice)

MESSAGE = "본인이 관리하는 고객의 자료만 표시했습니다. 그 외 고객의 {n}건은 표시하지 않았습니다."


class OwnCustomers(Policy):
    rewrites = True

    def __init__(self, options: dict):
        super().__init__(options)
        if not self.users:
            raise PolicyError("own customers: users is needed")
        self.masked = compile_patterns(options.get("masked_values"))
        if not self.masked:
            raise PolicyError("own customers: masked_values is needed")
        self.rewriter = SmallCountGuard(Schema.from_dict(options["schema"]), []) if options.get("schema") else None

    def before(self, query: Query) -> None:
        if self.rewriter is None:
            return
        try:
            rewritten, status = self.rewriter.prepare(query.statement)
        except Unverifiable:
            return  # the values themselves still show which rows belong to a masked customer
        if status == "ck":  # only customer-level rows need the helper column; an aggregate runs as written
            query.statement = rewritten

    def after(self, query: Query, result: dict) -> dict:
        columns = result["columns"]
        lowered = [c.lower() for c in columns]
        hidden = [i for i, c in enumerate(lowered) if c in (GUARD_K, GUARD_CK)]
        visible = [i for i in range(len(columns)) if i not in hidden]
        key = lowered.index(GUARD_CK) if GUARD_CK in lowered else None
        kept, removed = [], 0
        for row in result["rows"]:
            if (key is not None and is_masked(row[key], self.masked)) or any(is_masked(row[i], self.masked) for i in visible):
                removed += 1
                continue
            kept.append([row[i] for i in visible])
        out = dict(result, columns=[columns[i] for i in visible], rows=kept, row_count=len(kept),
                   policy={"own_customers_only": "applied", "removed_rows": removed})
        return with_notice(out, "own_customers.removed", MESSAGE.format(n=removed)) if removed else out
