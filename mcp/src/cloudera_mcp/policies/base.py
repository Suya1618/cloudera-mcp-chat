"""Result policies: what a site adds to a query beyond what Ranger decides.

Ranger stays the security boundary. A policy covers what can only be judged from the statement or from the result
itself: too few customers behind a figure, the form a stand-in value is shown in. Policies are listed in one file,
POLICY_FILE, written in TOML. Without that file none applies and every statement runs as written.

    [common]
    masked_values = ['^C[A-Z]{8}$']

    [[policies]]
    use = "small_count"
    users = ["planner"]
    minimum = 5

    [[policies]]
    use = "policies/own_customers.py:OwnCustomers"
    users = ["advisor"]

    [[policies]]
    use = "display_masks"
    masks = [['^C[A-Z]{8}$', 'C********']]

`use` names a policy that comes with the server (see BUILT_IN), or `file.py:Class` for one a site wrote; the path
is taken from the folder of the policy file. Each policy is given its own entry, on top of the values in `common`.
Under `[messages]` a site rewords the sentences of the built-in policies (see messages.py).

For one query, the policies that apply to the account run in the order listed: each `before`, then the statement,
then each `after`. A statement is rewritten once: of the policies that rewrite it, only the first that applies to the
account is used.
"""
from __future__ import annotations

import importlib
import importlib.util
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import PolicyError
from ..messages import Messages

BUILT_IN = {
    "small_count": "cloudera_mcp.policies.small_count:SmallCount",
    "column_masks": "cloudera_mcp.policies.masks:ColumnMasks",
    "display_masks": "cloudera_mcp.policies.masks:DisplayMasks",
}
TOP_LEVEL = {"common", "policies", "messages"}


@dataclass
class Query:
    user: str
    statement: str            # what will run; a policy whose `rewrites` is True may replace it in `before`
    asked: str = ""           # what the caller asked for
    session: str = ""         # the session the caller named, or ""
    notes: dict = field(default_factory=dict)   # what a policy keeps between `before` and `after`, under its own key


class Policy:
    """Base of every policy. A site's own policy subclasses this and is named in the policy file with `file.py:Class`."""

    rewrites = False   # True when `before` may replace the statement

    def __init__(self, options: dict):
        self.options = options
        users = options.get("users")
        if users is not None and not (isinstance(users, list) and all(isinstance(u, str) for u in users)):
            raise PolicyError("users must be a list of account names")
        self.users = None if users is None else set(users)
        self.messages = Messages()

    def use_messages(self, messages: Messages) -> None:
        """The sentences of the built-in policies as this site words them."""
        self.messages = messages

    def applies_to(self, user: str) -> bool:
        """Without `users` a policy applies to every account."""
        return self.users is None or user in self.users

    def before(self, query: Query) -> None:
        """Look at the statement before it runs: replace `query.statement`, or raise QueryRejected to refuse it."""

    def after(self, query: Query, result: dict) -> dict:
        """Return the result the account may see."""
        return result


def with_notice(result: dict, code: str, text: str) -> dict:
    """The result with one more notice: `notice` is what the person is told, `notices` says which notices they are.
    A site's own policy uses a code of its own, such as "own_customers.removed"."""
    return dict(result, notice=" ".join(part for part in (result.get("notice"), text) if part),
                notices=list(result.get("notices") or []) + [{"code": code, "text": text}])


class Policies:
    """The policies of a site, in the order of the policy file."""

    def __init__(self, policies: list[Policy] | None = None, names: list[str] | None = None):
        self.policies = list(policies or [])
        self.names = list(names or [type(p).__name__ for p in self.policies])

    def __len__(self) -> int:
        return len(self.policies)

    def for_user(self, user: str) -> list[Policy]:
        chosen, rewritten = [], False
        for policy in self.policies:
            if not policy.applies_to(user):
                continue
            if policy.rewrites:
                if rewritten:
                    continue
                rewritten = True
            chosen.append(policy)
        return chosen

    def run(self, query: Query, execute) -> dict:
        """`execute(statement)` runs a statement as the account and returns its result."""
        query.asked = query.asked or query.statement
        applied = self.for_user(query.user)
        for policy in applied:
            policy.before(query)
        result = execute(query.statement)
        for policy in applied:
            result = policy.after(query, result)
        if query.statement != query.asked:
            # the record of a query names the statement that ran, not only the one that was asked for
            result = dict(result, policy=dict(result.get("policy") or {}, executed_statement=query.statement))
        return result


def _class(use: str, folder: Path, loaded: dict):
    if use in BUILT_IN:
        module_name, _, class_name = BUILT_IN[use].partition(":")
        module = importlib.import_module(module_name)
    else:
        file_name, _, class_name = use.rpartition(":")
        if not file_name.endswith(".py") or not class_name:
            raise PolicyError(f"unknown policy: use one of {', '.join(sorted(BUILT_IN))}, or file.py:Class for the site's own")
        path = Path(file_name) if Path(file_name).is_absolute() else folder / file_name
        if not path.is_file():
            raise PolicyError(f"policy code not found: {path}")
        module = loaded.get(path)
        if module is None:
            spec = importlib.util.spec_from_file_location(f"cloudera_mcp_site_{path.stem}", path)
            module = loaded[path] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
    found = getattr(module, class_name, None)
    if not (isinstance(found, type) and issubclass(found, Policy)):
        raise PolicyError(f"{class_name} is not a Policy class")
    return found


def _codes(table, prefix: str = "") -> dict | None:
    """What a site wrote under [messages], as {code: sentence}. A code has a dot in it, and TOML reads a dot in a bare
    key as a table inside a table: `small_count.detail = "..."` and `"small_count.detail" = "..."` mean the same here."""
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ValueError("must be a table of code = sentence")
    codes: dict = {}
    for key, value in table.items():
        codes.update(_codes(value, f"{prefix}{key}.") if isinstance(value, dict) else {f"{prefix}{key}": value})
    return codes


def load(path: str) -> Policies:
    """The policies the file lists. Anything wrong with the file is an error: a site that asked for a protection must
    not be started without it."""
    if not path:
        return Policies()
    file = Path(path)
    try:
        raw = tomllib.loads(file.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PolicyError(f"POLICY_FILE cannot be read: {exc}") from None
    except ValueError as exc:   # a TOML error, or text that is not UTF-8
        raise PolicyError(f"POLICY_FILE is not valid TOML: {exc} (see examples/policy.toml for the form)") from None
    if not isinstance(raw.get("policies"), list):
        raise PolicyError("POLICY_FILE must list its policies, each under [[policies]]")
    if set(raw) - TOP_LEVEL:
        raise PolicyError(f"POLICY_FILE has unknown entries: {', '.join(sorted(set(raw) - TOP_LEVEL))}")
    common = raw.get("common") or {}
    if not isinstance(common, dict):
        raise PolicyError("[common] in POLICY_FILE must be a table")
    try:
        messages = Messages(_codes(raw.get("messages")))
    except ValueError as exc:
        raise PolicyError(f"[messages] in POLICY_FILE: {exc}") from None
    policies, names, loaded = [], [], {}
    for number, entry in enumerate(raw["policies"], 1):
        if not isinstance(entry, dict) or not isinstance(entry.get("use"), str):
            raise PolicyError(f"policy {number} in POLICY_FILE needs `use`")
        try:
            policies.append(_class(entry["use"], file.parent, loaded)({**common, **entry}))
        except PolicyError as exc:
            raise PolicyError(f"policy {number} ({entry['use']}): {exc}") from None
        except (KeyError, TypeError, ValueError, re.error) as exc:
            raise PolicyError(f"policy {number} ({entry['use']}): {exc!r}") from None
        policies[-1].use_messages(messages)
        names.append(entry["use"])
    return Policies(policies, names)
