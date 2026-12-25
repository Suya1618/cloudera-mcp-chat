import pytest

from cloudera_mcp.policies.masks import ColumnMasks, DisplayMasks, compile_masks, compile_patterns, without_identifiers
from cloudera_mcp.policies import PolicyError, Query

MASKS = [[r"^(\d{2})[A-Z]{6}(\d{2})$", r"\1******\2"], [r"^M[A-Z]{7}$", "M*******"]]
MASKED = [r"^\d{2}[A-Z]{6}\d{2}$", r"^M[A-Z]{7}$", r"^\*{3}$", r"^\*{6}-\*{7}$", r"^\*{3}-\*{4}-\*{4}$"]
QUERY = Query(user="advisor", statement="select 1")


def test_surrogates_are_shown_in_the_documented_masked_form_and_real_values_are_untouched():
    out = DisplayMasks({"masks": MASKS}).after(QUERY, {
        "columns": ["계약번호", "고객번호", "금액", "메모"],
        "rows": [["41ZKQWMP07", "MXKQTZPW", 10, "41ZKQWMP07 포함 문장"], ["4100381207", "M4071253", None, "ABCDE"]]})
    assert out["rows"] == [["41******07", "M*******", 10, "41ZKQWMP07 포함 문장"], ["4100381207", "M4071253", None, "ABCDE"]]


def test_display_masks_apply_to_every_account_unless_users_are_named():
    assert DisplayMasks({"masks": MASKS}).applies_to("anyone")
    named = DisplayMasks({"masks": MASKS, "users": ["advisor"]})
    assert named.applies_to("advisor") and not named.applies_to("analyst")


def test_aggregate_only_account_gets_no_column_with_customer_identification():
    masked = compile_patterns(MASKED)
    result = {"columns": ["지점", "대표고객", "이름", "고객수"], "rows": [["B101", "MXKQTZPW", "***", 40], ["B102", "MQWERTYU", "***", 55]],
              "row_count": 2, "notice": "앞선 안내."}
    out = without_identifiers(result, masked)
    assert out["columns"] == ["지점", "고객수"] and out["rows"] == [["B101", 40], ["B102", 55]]
    assert "대표고객, 이름" in out["notice"] and out["notice"].startswith("앞선 안내.")
    same = {"columns": ["지점", "고객수"], "rows": [["B101", 40]], "row_count": 1}
    assert without_identifiers(same, masked) is same
    only = without_identifiers({"columns": ["계약"], "rows": [["41ZKQWMP07"]], "row_count": 1}, masked)
    assert only["columns"] == [] and only["rows"] == [] and only["row_count"] == 0


def test_what_the_policy_file_gives_is_checked():
    for wrong in (["no-pair"], [["only-one"]], [["a", 1]]):
        with pytest.raises(PolicyError):
            compile_masks(wrong)
    with pytest.raises(PolicyError):
        compile_patterns([1])
    for policy in (DisplayMasks, ColumnMasks):
        with pytest.raises(PolicyError):
            policy({"masks": []})
    assert compile_masks(None) == [] and compile_patterns(None) == []


def test_stand_in_birth_date_is_shown_as_its_year_for_the_listed_accounts_only():
    p = ColumnMasks({"users": ["advisor"], "masks": [[r"^(\d{4})-(?:01-01|12-31)$", r"\1"]]})
    result = {"columns": ["고객", "생년월일", "개설일"], "rows": [["가", "1981-01-01", "2020-01-01"], ["나", "1975-12-31", "2019-03-02"], ["다", None, "2018-12-31"]]}
    out = p.after(QUERY, result)
    assert [r[1] for r in out["rows"]] == ["1981", "1975", None]
    assert [r[2] for r in out["rows"]] == ["2020-01-01", "2019-03-02", "2018-12-31"]   # a column with any other date is left alone
    assert p.applies_to("advisor") and not p.applies_to("analyst")                     # real dates of other accounts stay
    assert result["rows"][0][1] == "1981-01-01"                                         # the input is not modified
