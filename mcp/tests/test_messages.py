"""The sentences written for a person: each has a code, a site may reword them, a refusal names its code."""

import pytest

from cloudera_mcp.errors import QueryRejected
from cloudera_mcp.sql.guard import check_read_only
from cloudera_mcp.messages import DEFAULTS, REFUSED, Messages
from cloudera_mcp.policies import PolicyError, Query, load, with_notice
from conftest import to_toml

SCHEMA = {"key": "customer_no", "direct": ["customers", "contracts"], "paths": {}, "safe": ["offices"]}
GROUPED = "SELECT branch_cd, COUNT(*) AS cnt FROM sales.customers GROUP BY branch_cd"


def policies(tmp_path, **top):
    file = tmp_path / "policy.toml"
    file.write_text(to_toml(dict({"policies": [{"use": "small_count", "users": ["planner"], "schema": SCHEMA}]}, **top)), encoding="utf-8")
    return load(str(file))


def grouped(policy, rows):
    query = Query(user="planner", statement=GROUPED)
    policy.before(query)
    return policy.after(query, {"columns": ["branch_cd", "cnt", "sc_guard_k"], "rows": rows, "row_count": len(rows), "truncated": False})


def test_every_sentence_fills_in_without_anything_missing():
    for code in DEFAULTS:
        assert "{" not in Messages().text(code, n=5, rows=2, columns="이름")


def test_a_refusal_names_its_code_and_keeps_the_sentence_for_the_person():
    for statement, code in (("drop table sales.orders", "query.read_only"), ("select 1; select 2", "query.single_statement")):
        with pytest.raises(QueryRejected) as error:
            check_read_only(statement)
        found = REFUSED.match(str(error.value))
        assert error.value.code == code and found.group(1) == code and found.group(2) == DEFAULTS[code]
    plain = QueryRejected("empty query")
    assert str(plain) == "empty query" and plain.code == ""          # no code: not written for the person who asked


def test_a_statement_that_cannot_be_checked_is_refused_with_its_code(tmp_path):
    policy = policies(tmp_path).policies[0]
    with pytest.raises(QueryRejected) as error:
        policy.before(Query(user="planner", statement="SELECT * FROM sales.other_table"))
    assert str(error.value).startswith("refused[small_count.unverifiable]: ")


def test_a_result_says_which_notices_it_carries(tmp_path):
    out = grouped(policies(tmp_path).policies[0], [["B101", 40, 40], ["B102", 2, 2]])
    assert out["rows"] == [["B101", 40]] and out["suppressed_rows"] == 1
    assert out["notices"] == [{"code": "small_count.suppressed", "text": Messages().text("small_count.suppressed", n=5, rows=1)}]
    assert out["notice"] == out["notices"][0]["text"]
    clean = grouped(policies(tmp_path).policies[0], [["B101", 40, 40]])
    assert "notice" not in clean and "notices" not in clean         # nothing withheld, nothing to tell


def test_notices_add_up_in_the_order_they_were_given():
    out = with_notice(with_notice({"rows": []}, "a.one", "첫째."), "b.two", "둘째.")
    assert out["notice"] == "첫째. 둘째." and [n["code"] for n in out["notices"]] == ["a.one", "b.two"]


def test_a_site_rewords_a_sentence_in_the_policy_file(tmp_path):
    reworded = {"small_count.suppressed": "가입자 {n}명 미만인 항목 {rows}개는 표시하지 않았습니다.", "small_count.detail": "집계만 조회할 수 있습니다."}
    loaded = policies(tmp_path, messages=reworded)
    out = grouped(loaded.policies[0], [["B101", 40, 40], ["B102", 2, 2]])
    assert out["notices"] == [{"code": "small_count.suppressed", "text": "가입자 5명 미만인 항목 1개는 표시하지 않았습니다."}]
    assert loaded.policies[0].messages.text("small_count.below_minimum", n=5) == DEFAULTS["small_count.below_minimum"].format(n=5)


@pytest.mark.parametrize("reworded,says", [
    ({"small_count.supressed": "오타"}, "is not a sentence that can be reworded"),
    ({"query.read_only": "조회만"}, "is not a sentence that can be reworded"),
    ({"small_count.detail": "{who}는 볼 수 없습니다."}, "has no {who} to fill in"),
    ({"small_count.detail": ""}, "needs a sentence"),
    ({"small_count.detail": "{n"}, "small_count.detail"),
    (["small_count.detail"], "must be a table"),
])
def test_a_rewording_that_cannot_be_used_stops_the_server(tmp_path, reworded, says):
    with pytest.raises(PolicyError) as error:
        policies(tmp_path, messages=reworded)
    assert "[messages] in POLICY_FILE" in str(error.value) and says in str(error.value)


def test_a_code_under_messages_reads_the_same_with_or_without_quotes(tmp_path):
    for written in ('small_count.detail = "집계만 볼 수 있습니다."', '"small_count.detail" = "집계만 볼 수 있습니다."',
                    '[messages.small_count]\ndetail = "집계만 볼 수 있습니다."'):
        file = tmp_path / "policy.toml"
        head = "" if written.startswith("[") else "[messages]\n"
        file.write_text(to_toml({"policies": [{"use": "small_count", "users": ["planner"], "schema": SCHEMA}]}) + head + written + "\n", encoding="utf-8")
        assert load(str(file)).policies[0].messages.text("small_count.detail", n=5) == "집계만 볼 수 있습니다."
