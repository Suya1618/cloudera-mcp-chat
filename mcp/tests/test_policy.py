"""The policy file, the order policies run in, and a site's own policy loaded from a file."""
from pathlib import Path

import pytest

from cloudera_mcp.settings import REMOVED_SETTINGS, Settings
from conftest import to_toml
from cloudera_mcp.policies import Policies, Policy, PolicyError, Query, load
from cloudera_mcp.policies.small_count import GUARD_CK

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
OWN = f"{EXAMPLES / 'policies' / 'own_customers.py'}:OwnCustomers"
MASKED = [r"^\d{2}[A-Z]{6}\d{2}$", r"^M[A-Z]{7}$", r"^\*{3}$", r"^\*{6}-\*{7}$", r"^\*{3}-\*{4}-\*{4}$"]
SCHEMA = {"key": "customer_no", "direct": ["customers", "contracts"], "paths": {}, "safe": ["offices"]}


def write(tmp_path, content) -> str:
    file = tmp_path / "policy.toml"
    file.write_text(content if isinstance(content, str) else to_toml(content), encoding="utf-8")
    return str(file)


class Tagging(Policy):
    """Rewrites the statement and marks the result, so the order of the calls can be read back."""
    rewrites = True

    def before(self, query):
        query.statement += f" /*{self.options['tag']}*/"

    def after(self, query, result):
        return dict(result, seen=result.get("seen", []) + [self.options["tag"]])


class Marking(Tagging):
    rewrites = False

    def before(self, query):
        query.notes.setdefault("before", []).append(self.options["tag"])


# ── the order policies run in ───────────────────────────────────────────────────────────────
def test_without_policies_the_statement_runs_as_written():
    ran = []
    out = Policies().run(Query(user="advisor", statement="select 1"), lambda sql: ran.append(sql) or {"rows": []})
    assert ran == ["select 1"] and out == {"rows": []}


def test_policies_run_in_the_order_listed_and_only_for_their_accounts():
    policies = Policies([Marking({"tag": "a"}), Marking({"tag": "b", "users": ["planner"]}), Marking({"tag": "c"})])
    query = Query(user="advisor", statement="select 1")
    out = policies.run(query, lambda sql: {"rows": []})
    assert query.notes["before"] == ["a", "c"] and out["seen"] == ["a", "c"]
    assert "policy" not in out                                   # nothing was rewritten, so nothing is noted


def test_a_statement_is_rewritten_once_by_the_first_policy_that_applies():
    policies = Policies([Tagging({"tag": "first", "users": ["planner"]}), Tagging({"tag": "second"}), Marking({"tag": "m"})])
    ran = []
    out = policies.run(Query(user="planner", statement="select 1"), lambda sql: ran.append(sql) or {"rows": []})
    assert ran == ["select 1 /*first*/"] and out["seen"] == ["first", "m"]
    assert out["policy"]["executed_statement"] == "select 1 /*first*/"   # the record names the statement that ran
    ran.clear()
    policies.run(Query(user="advisor", statement="select 1"), lambda sql: ran.append(sql) or {"rows": []})
    assert ran == ["select 1 /*second*/"]                        # not a `first` account: the next rewriting policy is used


# ── the policy file ─────────────────────────────────────────────────────────────────────────
def test_no_file_means_no_policies():
    assert len(load("")) == 0


def test_a_policy_starts_from_common_and_its_own_entry_wins(tmp_path):
    policies = load(write(tmp_path, {
        "common": {"schema": SCHEMA, "masked_values": MASKED, "minimum": 9},
        "policies": [{"use": "small_count", "users": ["planner"], "minimum": 3},
                     {"use": "display_masks", "masks": [["^M[A-Z]{7}$", "M*******"]]}]}))
    assert policies.names == ["small_count", "display_masks"]
    assert policies.policies[0].guard.minimum == 3 and len(policies.policies[0].masked) == len(MASKED)
    assert [type(p).__name__ for p in policies.for_user("planner")] == ["SmallCount", "DisplayMasks"]
    assert [type(p).__name__ for p in policies.for_user("analyst")] == ["DisplayMasks"]


@pytest.mark.parametrize("content,says", [
    ("policies = [", "not valid TOML"),
    ('{"policies": []}', "not valid TOML"),   # the form this file had before it was TOML
    ("", "must list its policies"),
    ({"policies": "small_count"}, "must list its policies"),
    ({"policies": [], "common": "x"}, "[common] in POLICY_FILE must be a table"),
    ({"policies": [], "polices": []}, "unknown entries: polices"),
    ({"policies": [{"users": ["planner"]}]}, "needs `use`"),
    ({"policies": [{"use": "small_counts", "users": ["planner"]}]}, "unknown policy"),
    ({"policies": [{"use": "small_count", "schema": SCHEMA}]}, "needs users"),
    ({"policies": [{"use": "small_count", "users": ["planner"]}]}, "needs schema"),
    ({"policies": [{"use": "small_count", "users": ["planner"], "schema": {"direct": ["customers"]}}]}, '"key"'),
    ({"policies": [{"use": "small_count", "users": "planner", "schema": SCHEMA}]}, "list of account names"),
    ({"policies": [{"use": "display_masks", "masks": [["(", "x"]]}]}, "policy 1 (display_masks)"),
    ({"policies": [{"use": "missing.py:Rule"}]}, "policy code not found"),
])
def test_a_file_that_is_wrong_is_refused_with_the_reason(tmp_path, content, says):
    with pytest.raises(PolicyError) as error:
        load(write(tmp_path, content))
    assert says in str(error.value)


def test_a_file_that_cannot_be_read_is_refused(tmp_path):
    with pytest.raises(PolicyError):
        load(str(tmp_path / "absent.toml"))


# ── a site's own policy ─────────────────────────────────────────────────────────────────────
def test_a_site_policy_is_loaded_from_a_file_next_to_the_policy_file(tmp_path):
    (tmp_path / "policies").mkdir()
    (tmp_path / "policies" / "mine.py").write_text(
        "from cloudera_mcp.policies import Policy\n\n"
        "class Mine(Policy):\n"
        "    def after(self, query, result):\n"
        "        return dict(result, notice=self.options['say'] + ' ' + query.user)\n\n"
        "class NotOne:\n    pass\n")
    policies = load(write(tmp_path, {"policies": [{"use": "policies/mine.py:Mine", "say": "hello"}]}))
    assert policies.run(Query(user="advisor", statement="select 1"), lambda sql: {"rows": []})["notice"] == "hello advisor"
    for use in ("policies/mine.py:NotOne", "policies/mine.py:Absent"):
        with pytest.raises(PolicyError) as error:
            load(write(tmp_path, {"policies": [{"use": use}]}))
        assert "is not a Policy class" in str(error.value)


def test_the_example_file_loads_as_it_is():
    policies = load(str(EXAMPLES / "policy.toml"))
    assert policies.names == ["small_count", "policies/own_customers.py:OwnCustomers", "column_masks", "display_masks"]


def own(tmp_path, **more):
    return load(write(tmp_path, {"policies": [dict({"use": OWN, "users": ["advisor"], "masked_values": MASKED}, **more)]})).policies[0]


def test_example_own_customers_leaves_out_rows_of_a_masked_customer(tmp_path):
    policy, query = own(tmp_path), Query(user="advisor", statement="select 1")
    # customer-level rows: the helper column tells whose row it is even when no identifying column was selected
    out = policy.after(query, {"columns": ["등급", GUARD_CK], "rows": [["VIP", "M4071253"], ["일반", "MXKQTZPW"], ["일반", "M9930148"]], "row_count": 3})
    assert out["columns"] == ["등급"] and out["rows"] == [["VIP"], ["일반"]] and out["row_count"] == 2
    assert "1건" in out["notice"] and out["policy"]["removed_rows"] == 1
    # without the helper column the values decide: a surrogate, a starred name, fully masked numbers
    out = policy.after(query, {"columns": ["고객명", "휴대전화"], "rows": [["김철수", "010-****-1234"], ["***", "***-****-****"]], "row_count": 2})
    assert out["rows"] == [["김철수", "010-****-1234"]]  # a partly masked number of an own customer stays
    # an aggregate over the whole branch has nothing to remove
    out = policy.after(query, {"columns": ["지점", "고객수"], "rows": [["중앙지점", 412]], "row_count": 1})
    assert out["rows"] == [["중앙지점", 412]] and "notice" not in out


def test_example_own_customers_brings_the_customer_key_along_only_for_customer_level_rows(tmp_path):
    policy = own(tmp_path, schema=SCHEMA)
    rows = Query(user="advisor", statement="SELECT grade, contract_no FROM sales.contracts")
    policy.before(rows)
    assert GUARD_CK in rows.statement.lower()
    total = Query(user="advisor", statement="SELECT COUNT(*) FROM sales.customers")
    policy.before(total)
    assert total.statement == "SELECT COUNT(*) FROM sales.customers"   # an aggregate runs as written
    unknown = Query(user="advisor", statement="SELECT * FROM sales.other_table")
    policy.before(unknown)
    assert unknown.statement == "SELECT * FROM sales.other_table"       # not understood: the values decide afterwards
    without_schema = Query(user="advisor", statement="SELECT grade, contract_no FROM sales.contracts")
    own(tmp_path).before(without_schema)
    assert without_schema.statement == "SELECT grade, contract_no FROM sales.contracts"


# ── settings ────────────────────────────────────────────────────────────────────────────────
def test_a_setting_that_moved_to_the_policy_file_stops_the_server(monkeypatch):
    for name in REMOVED_SETTINGS:
        monkeypatch.setenv(name, "planner")
        assert any(name in problem and "POLICY_FILE" in problem for problem in Settings().check())
        monkeypatch.delenv(name)
    assert not any("POLICY_FILE" in problem for problem in Settings().check())


def test_a_wrong_policy_file_stops_the_server(monkeypatch, tmp_path):
    monkeypatch.setenv("POLICY_FILE", write(tmp_path, {"policies": [{"use": "nothing"}]}))
    assert any("unknown policy" in problem for problem in Settings().check())
    monkeypatch.setenv("POLICY_FILE", write(tmp_path, {"policies": []}))
    assert not any("polic" in problem.lower() for problem in Settings().check())
