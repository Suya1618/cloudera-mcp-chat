"""The form values are shown in, decided from the values the database returned.

The database masks by role: for a customer the account may not see in the clear it returns surrogates (stable
stand-ins that keep joins and counts correct) and fixed masks. The policies here turn those into the form a site
documents, on the way out, without touching how the statement joins or aggregates:

  display_masks   a value of a given form is shown in its documented masked form (for example 200BFKGL01 -> 200*****01)
  column_masks    the same, but only when every value of a column has the form (for example a date of birth whose
                  month and day are not real is shown as its year)
"""
from __future__ import annotations

import re

from ..errors import PolicyError
from ..messages import Messages
from .base import Policy, Query, with_notice


def compile_masks(pairs) -> list[tuple[re.Pattern, str]]:
    """[[pattern, replacement], ...], the replacement in re.sub syntax. A pattern must match the whole value."""
    out = []
    for pair in pairs or []:
        if not (isinstance(pair, (list, tuple)) and len(pair) == 2 and all(isinstance(part, str) for part in pair)):
            raise PolicyError(f"a mask is [pattern, replacement]: {pair!r}")
        out.append((re.compile(pair[0]), pair[1]))
    return out


def compile_patterns(items) -> list[re.Pattern]:
    if not all(isinstance(item, str) for item in items or []):
        raise PolicyError("patterns must be a list of regular expressions")
    return [re.compile(item) for item in items or []]


def is_masked(value, patterns: list[re.Pattern]) -> bool:
    return isinstance(value, str) and any(pattern.fullmatch(value) for pattern in patterns)


def without_identifiers(result: dict, masked: list[re.Pattern], messages: Messages | None = None) -> dict:
    """For an aggregate-only account: leave out every column in which a customer's masked identification appears."""
    columns = result["columns"]
    drop = [i for i in range(len(columns)) if any(is_masked(row[i], masked) for row in result["rows"])]
    if not drop:
        return result
    keep = [i for i in range(len(columns)) if i not in drop]
    told = (messages or Messages()).text("small_count.identifier_columns", columns=", ".join(str(columns[i]) for i in drop))
    rows = [[row[i] for i in keep] for row in result["rows"]] if keep else []
    out = dict(result, columns=[columns[i] for i in keep], rows=rows, row_count=len(rows),
               policy=dict(result.get("policy") or {}, identifier_columns_removed=len(drop)))
    return with_notice(out, "small_count.identifier_columns", told)


class DisplayMasks(Policy):
    """`masks`: [[pattern, replacement], ...]. Joins and counts already happened in the database."""

    def __init__(self, options: dict):
        super().__init__(options)
        self.masks = compile_masks(options.get("masks"))
        if not self.masks:
            raise PolicyError("display_masks needs masks")

    def after(self, query: Query, result: dict) -> dict:
        def shown(value):
            if isinstance(value, str):
                for pattern, replacement in self.masks:
                    if pattern.fullmatch(value):
                        return pattern.sub(replacement, value)
            return value
        return dict(result, rows=[[shown(value) for value in row] for row in result["rows"]])


class ColumnMasks(Policy):
    """`masks`: [[pattern, replacement], ...], applied to a column only when every value in it has the form."""

    def __init__(self, options: dict):
        super().__init__(options)
        self.masks = compile_masks(options.get("masks"))
        if not self.masks:
            raise PolicyError("column_masks needs masks")

    def after(self, query: Query, result: dict) -> dict:
        if not result["rows"]:
            return result
        rows = [list(row) for row in result["rows"]]
        for index in range(len(result["columns"])):
            values = [row[index] for row in rows if row[index] is not None]
            for pattern, replacement in self.masks:
                if values and all(isinstance(value, str) and pattern.fullmatch(value) for value in values):
                    for row in rows:
                        if row[index] is not None:
                            row[index] = pattern.sub(replacement, row[index])
                    break
        return dict(result, rows=rows)
