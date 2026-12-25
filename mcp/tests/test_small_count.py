import json
import pytest
from cloudera_mcp.policies.small_count import GUARD_CK, GUARD_K, Rewriter, Schema, SmallCountGuard, Unverifiable

SCHEMA = Schema.from_json(json.dumps({"customer_key": "customer_no", "direct": ["customers", "contracts"],
    "paths": {"orders": [["contracts", "contract_no"]], "payments": [["orders", "order_no"], ["contracts", "contract_no"]], "balances": [["contracts", "contract_no"]]},
    "safe": ["offices", "targets"]}))


def rw(sql):
    return Rewriter(SCHEMA).rewrite(sql)


def test_no_customer_data_is_untouched():
    sql = "SELECT office_cd, office_name FROM sales.offices WHERE office_level = '30'"
    assert rw(sql) == (sql, "none")


def test_aggregate_over_direct_table_counts_customers():
    out, status = rw("SELECT grade, COUNT(*) n FROM sales.customers GROUP BY grade")
    assert status == "k" and f"COUNT(DISTINCT customers.customer_no) AS {GUARD_K}" in out


def test_aggregate_over_indirect_table_adds_key_preserving_joins_and_qualifies_columns():
    out, status = rw("SELECT SUM(balance_amount) FROM sales.balances WHERE contract_no <> 'x' AND as_of_dt = '2026-12-10'")
    assert status == "k"
    assert "LEFT JOIN sales.contracts AS sc_j1 ON balances.contract_no = sc_j1.contract_no" in out
    assert "WHERE balances.contract_no <> 'x'" in out and f"COUNT(DISTINCT sc_j1.customer_no) AS {GUARD_K}" in out


def test_two_hop_path_from_executions():
    out, _ = rw("SELECT SUM(paid_amount) FROM sales.payments WHERE payment_status = '10'")
    assert "LEFT JOIN sales.orders AS sc_j1 ON payments.order_no = sc_j1.order_no" in out
    assert "LEFT JOIN sales.contracts AS sc_j2 ON sc_j1.contract_no = sc_j2.contract_no" in out


def test_existing_join_to_account_is_reused():
    out, _ = rw("SELECT a.home_office_cd, SUM(e.paid_amount) FROM payments e JOIN orders o ON e.order_no=o.order_no JOIN contracts a ON o.contract_no=a.contract_no GROUP BY a.home_office_cd")
    assert "sc_j" not in out and f"COUNT(DISTINCT a.customer_no) AS {GUARD_K}" in out


def test_count_is_carried_through_cte_and_outer_join():
    out, status = rw("WITH p AS (SELECT a.home_office_cd org, SUM(b.balance_amount) amt FROM balances b JOIN contracts a ON b.contract_no=a.contract_no GROUP BY a.home_office_cd) "
                     "SELECT o.office_name, p.amt FROM offices o LEFT JOIN p ON p.org = o.office_cd ORDER BY p.amt DESC LIMIT 3")
    assert status == "k" and f"p.{GUARD_K} AS {GUARD_K}" in out and out.count(GUARD_K) == 3


def test_row_level_cte_exposes_key_and_outer_aggregate_counts_it():
    out, status = rw("WITH x AS (SELECT a.home_office_cd org, b.balance_amount FROM balances b JOIN contracts a ON b.contract_no=a.contract_no) SELECT org, SUM(balance_amount) FROM x GROUP BY org")
    assert status == "k" and f"a.customer_no AS {GUARD_CK}" in out and f"COUNT(DISTINCT x.{GUARD_CK}) AS {GUARD_K}" in out


def test_customer_level_rows_are_flagged():
    assert rw("SELECT customer_no, customer_name FROM customers WHERE grade = '01'")[1] == "ck"


def test_distinct_becomes_group_by():
    out, status = rw("SELECT DISTINCT grade FROM customers")
    assert status == "k" and "DISTINCT grade" not in out and "GROUP BY grade" in out


@pytest.mark.parametrize("sql", [
    "SELECT (SELECT COUNT(*) FROM customers) AS n",
    "SELECT customer_no FROM customers UNION ALL SELECT customer_no FROM contracts",
    "SELECT SUM(balance_amount) FROM sales.balances_tmp",
    "this is not sql (",
])
def test_unverifiable_statements_are_refused(sql):
    with pytest.raises(Unverifiable):
        rw(sql)


def guard():
    return SmallCountGuard(SCHEMA, ["planner"], 5)


def test_release_suppresses_small_groups_and_strips_helper_column():
    result = {"columns": ["grade", "n", GUARD_K], "rows": [["VVIP", 100, 100], ["X", 3, 3], ["Y", 9, None]], "truncated": False, "duration_ms": 1}
    out = guard().release("planner", "select grade, count(*) from customers group by grade", "k", result)
    assert out["columns"] == ["grade", "n"] and out["rows"] == [["VVIP", 100]] and out["suppressed_rows"] == 2
    assert "5명 미만" in out["notice"] and out["policy"]["small_count_protection"] == "applied"


def test_release_blocks_customer_level_rows():
    result = {"columns": ["customer_name", GUARD_CK], "rows": [["kim", "C1"], ["lee", "C2"]], "truncated": False}
    out = guard().release("planner", "select customer_name from customers", "ck", result)
    assert out["rows"] == [] and out["columns"] == ["customer_name"] and "C1" not in json.dumps(out)


def test_difference_with_earlier_result_is_blocked():
    g = guard()
    first = g.release("planner", "select count(*) from customers where grade = '01'", "k", {"columns": ["n", GUARD_K], "rows": [[100, 100]]})
    assert first["rows"] == [[100]]
    second = g.release("planner", "select count(*) from customers where grade = '01' and customer_no <> 'C7'", "k", {"columns": ["n", GUARD_K], "rows": [[99, 99]]})
    assert second["rows"] == [] and "앞선 조회" in second["notice"]
    third = g.release("planner", "select count(*) from customers where grade = '02'", "k", {"columns": ["n", GUARD_K], "rows": [[400, 400]]})
    assert third["rows"] == [[400]]  # a large difference reveals no small group
    other = g.release("hq_mgr", "select count(*) from customers where customer_no <> 'C7'", "k", {"columns": ["n", GUARD_K], "rows": [[99, 99]]})
    assert other["rows"] == [[99]]  # history is per account


def test_applies_only_to_configured_accounts():
    assert guard().applies_to("planner") and not guard().applies_to("analyst")


def test_select_alias_in_group_and_order_is_not_qualified():
    out, _ = rw("SELECT substr(cast(paid_dt as string),1,7) AS ym, SUM(fee_amount) FROM payments WHERE payment_status='10' GROUP BY ym ORDER BY ym")
    assert "GROUP BY ym ORDER BY ym" in out and "payments.paid_dt" in out and "payments.ym" not in out


def test_per_customer_groups_get_the_detail_message():
    out = guard().release("planner", "select customer_no, sum(x) from customers group by customer_no", "k",
                          {"columns": ["customer_no", "s", GUARD_K], "rows": [["C1", 10, 1], ["C2", 20, 1]]})
    assert out["rows"] == [] and "고객 단위 상세" in out["notice"]


def test_count_of_customers_meeting_a_per_customer_total():
    out, status = Rewriter(SCHEMA).rewrite(
        "SELECT COUNT(*) AS n FROM (SELECT c.customer_no, SUM(a.amt) AS t FROM contracts a JOIN customers c ON a.customer_no = c.customer_no "
        "GROUP BY c.customer_no) x WHERE x.t >= 100")
    assert status == "k" and f"COUNT(DISTINCT x.{GUARD_CK}) AS {GUARD_K}" in out and f"AS {GUARD_CK}" in out
    # the per-customer totals themselves stay customer-level rows
    _, status = Rewriter(SCHEMA).rewrite("SELECT a.customer_no, SUM(a.amt) AS t FROM contracts a GROUP BY a.customer_no")
    assert status == "ck"


def test_whole_after_parts_with_withheld_rows_is_blocked():
    from cloudera_mcp.policies.small_count import SmallCountGuard
    guard = SmallCountGuard(SCHEMA, ["u"], minimum=5)
    parts = {"columns": ["br", "n", GUARD_K], "rows": [["B101", 6, 6], ["B102", 2, 2], ["B103", 6, 6]]}
    out = guard.release("u", "SELECT br, COUNT(*) FROM customers GROUP BY br", "k", parts)
    assert out["row_count"] == 2 and out["suppressed_rows"] == 1
    whole = {"columns": ["n", GUARD_K], "rows": [[14, 14]]}
    out = guard.release("u", "SELECT COUNT(*) FROM customers", "k", whole)
    assert out["row_count"] == 0 and "제공할 수 없습니다" in out["notice"]
    # the other order: the whole first, then the parts
    guard = SmallCountGuard(SCHEMA, ["u"], minimum=5)
    assert guard.release("u", "SELECT COUNT(*) FROM customers", "k", whole)["row_count"] == 1
    assert guard.release("u", "SELECT br, COUNT(*) FROM customers GROUP BY br", "k", parts)["row_count"] == 0
    # an unrelated figure is not caught
    guard = SmallCountGuard(SCHEMA, ["u"], minimum=5)
    guard.release("u", "SELECT br, COUNT(*) FROM customers GROUP BY br", "k", parts)
    assert guard.release("u", "SELECT COUNT(*) FROM customers", "k", {"columns": ["n", GUARD_K], "rows": [[900, 900]]})["row_count"] == 1


def test_whole_and_parts_are_compared_only_over_the_same_data():
    from cloudera_mcp.policies.small_count import SmallCountGuard
    guard = SmallCountGuard(SCHEMA, ["u"], minimum=5)
    parts = {"columns": ["br", "n", GUARD_K], "rows": [["B101", 6, 6], ["B102", 2, 2], ["B103", 6, 6]]}
    # a single figure about other data, whose count happens to be close, does not block the grouped result
    guard.release("u", "SELECT SUM(balance_amount) FROM balances", "k", {"columns": ["n", GUARD_K], "rows": [[14, 14]]})
    assert guard.release("u", "SELECT br, COUNT(*) FROM customers GROUP BY br", "k", parts)["row_count"] == 2
    # nor is that figure blocked after the grouped result
    guard = SmallCountGuard(SCHEMA, ["u"], minimum=5)
    guard.release("u", "SELECT br, COUNT(*) FROM customers GROUP BY br", "k", parts)
    assert guard.release("u", "SELECT SUM(balance_amount) FROM balances", "k", {"columns": ["n", GUARD_K], "rows": [[14, 14]]})["row_count"] == 1


def test_same_statement_for_another_period_is_not_a_difference():
    from cloudera_mcp.policies.small_count import SmallCountGuard
    guard = SmallCountGuard(SCHEMA, ["u"], minimum=5)
    sql = "SELECT a.home_office_cd, SUM(b.amt) FROM balances b JOIN contracts a ON b.contract_no = a.contract_no WHERE b.as_of_month = '{}' GROUP BY a.home_office_cd"
    rows = lambda n: {"columns": ["br", "amt", GUARD_K], "rows": [["B101", 100, n], ["B102", 200, 40]]}
    assert guard.release("u", sql.format("202611"), "k", rows(30))["row_count"] == 2
    # another month: the counts differ by two, but the rows are another slice, so nothing is isolated
    assert guard.release("u", sql.format("202610"), "k", rows(28))["row_count"] == 2
    # the same for periods given as ranges that do not meet
    span = "SELECT a.home_office_cd, SUM(e.amt) FROM payments e JOIN contracts a ON e.contract_no = a.contract_no WHERE e.paid_dt >= '{}' AND e.paid_dt <= DATE '{}' GROUP BY a.home_office_cd"
    assert guard.release("u", span.format("2026-11-01", "2026-11-30"), "k", rows(30))["row_count"] == 2
    assert guard.release("u", span.format("2026-10-01", "2026-10-31"), "k", rows(28))["row_count"] == 2
    # a range inside the earlier one still isolates the customers of the days left out
    assert guard.release("u", span.format("2026-11-01", "2026-11-29"), "k", rows(28))["row_count"] == 0
    # and a narrower filter on the same slice is still caught
    guard = SmallCountGuard(SCHEMA, ["u"], minimum=5)
    narrow = "SELECT a.home_office_cd, SUM(b.amt) FROM balances b JOIN contracts a ON b.contract_no = a.contract_no WHERE b.as_of_month = '202611' AND a.tp <> '{}' GROUP BY a.home_office_cd"
    assert guard.release("u", narrow.format("x"), "k", rows(30))["row_count"] == 2
    assert guard.release("u", narrow.format("y"), "k", rows(28))["row_count"] == 0


def test_subtotal_rows_are_refused():
    import pytest
    from cloudera_mcp.policies.small_count import SmallCountGuard, Unverifiable
    guard = SmallCountGuard(SCHEMA, ["u"], minimum=5)
    for tail in ("GROUP BY ROLLUP(home_office_cd)", "GROUP BY home_office_cd WITH ROLLUP", "GROUP BY CUBE(home_office_cd)",
                 "GROUP BY home_office_cd GROUPING SETS ((home_office_cd), ())"):
        with pytest.raises(Unverifiable):
            guard.prepare(f"SELECT home_office_cd, COUNT(*) FROM customers {tail}")
    guard.prepare("SELECT home_office_cd, COUNT(*) FROM customers GROUP BY home_office_cd")


def test_whole_or_share_beside_withheld_groups_is_blocked():
    from cloudera_mcp.policies.small_count import SmallCountGuard
    rows = {"columns": ["br", "n", "pct", GUARD_K], "rows": [["B101", 6, 42.9, 6], ["B102", 2, 14.2, 2], ["B103", 6, 42.9, 6]]}
    share = "SELECT home_office_cd, COUNT(*), COUNT(*) * 100.0 / SUM(COUNT(*)) OVER () FROM customers GROUP BY home_office_cd"
    joined = ("SELECT g.br, g.n, g.n * 100.0 / t.n FROM (SELECT home_office_cd AS br, COUNT(*) AS n FROM customers GROUP BY home_office_cd) g "
              "CROSS JOIN (SELECT COUNT(*) AS n FROM customers) t")
    for sql in (share, joined):
        out = SmallCountGuard(SCHEMA, ["u"], minimum=5).release("u", sql, "k", rows)
        assert out["row_count"] == 0 and "합계나 비중" in out["notice"]
    # nothing withheld: the share is released; no whole in the statement: only the small group goes
    full = {"columns": rows["columns"], "rows": [r for r in rows["rows"] if r[3] >= 5]}
    assert SmallCountGuard(SCHEMA, ["u"], minimum=5).release("u", share, "k", full)["row_count"] == 2
    plain = "SELECT home_office_cd, COUNT(*) FROM customers GROUP BY home_office_cd"
    assert SmallCountGuard(SCHEMA, ["u"], minimum=5).release("u", plain, "k", rows)["row_count"] == 2
    per_customer = ("SELECT c.home_office_cd, COUNT(*) FROM (SELECT customer_no, MIN(opened_dt) d FROM contracts GROUP BY customer_no) f "
                    "JOIN customers c ON f.customer_no = c.customer_no GROUP BY c.home_office_cd")
    assert SmallCountGuard(SCHEMA, ["u"], minimum=5).release("u", per_customer, "k", rows)["row_count"] == 2


def test_row_conditions_are_not_a_second_aggregation():
    from cloudera_mcp.policies.small_count import SmallCountGuard
    guard = SmallCountGuard(SCHEMA, ["u"], minimum=5)
    sql = ("SELECT g.office_cd, g.target_value, n.c FROM targets g LEFT JOIN (SELECT a.home_office_cd, COUNT(DISTINCT a.customer_no) AS c FROM contracts a "
           "WHERE a.opened_dt = (SELECT MIN(a2.opened_dt) FROM contracts a2 WHERE a2.customer_no = a.customer_no) GROUP BY a.home_office_cd) n ON g.office_cd = n.home_office_cd")
    assert not guard._shares_a_whole(sql)
    rows = {"columns": ["org", "goal", "c", GUARD_K], "rows": [["B101", 6, 6, 6], ["B102", 2, 2, 2]]}
    assert guard.release("u", sql, "k", rows)["row_count"] == 1
    none = guard.release("u", "SELECT COUNT(*) FROM customers WHERE home_office_cd = 'X'", "k", {"columns": ["n", GUARD_K], "rows": [[0, 0]]})
    assert none["rows"] == [[0]] and "notice" not in none   # no customer and no figure: "none" is the answer
    hidden = guard.release("u", "SELECT SUM(amt) FROM contracts WHERE home_office_cd = 'X'", "k", {"columns": ["s", GUARD_K], "rows": [[1200, 0]]})
    assert hidden["row_count"] == 0 and "미만" in hidden["notice"]   # a figure with no customer behind it stays withheld


def test_results_are_compared_within_the_session_the_client_names():
    one = "select count(*) from customers where grade = '01'"
    other = "select count(*) from customers where grade = '01' and customer_no <> 'C7'"
    whole, less = {"columns": ["n", GUARD_K], "rows": [[100, 100]]}, {"columns": ["n", GUARD_K], "rows": [[99, 99]]}
    g = guard()
    g.release("planner", one, "k", whole, session="conversation-a")
    assert g.release("planner", other, "k", less, session="conversation-b")["rows"] == [[99]]   # another conversation: not set against it
    assert g.release("planner", other, "k", less, session="conversation-a")["rows"] == []        # the same conversation: blocked
    g = guard()
    g.release("planner", one, "k", whole)                                                        # a client that names no session
    assert g.release("planner", other, "k", less)["rows"] == []                                  # is compared across the account, as before


def test_a_figure_over_part_of_a_group_is_counted_on_that_part():
    out, status = Rewriter(SCHEMA).rewrite(
        "SELECT o.office_name, COUNT(DISTINCT CASE WHEN a.opened_dt >= '2026-11-01' THEN c.customer_no END) AS n "
        "FROM offices o LEFT JOIN customers c ON c.home_office_cd = o.office_cd LEFT JOIN contracts a ON a.customer_no = c.customer_no GROUP BY o.office_name")
    assert status == "k"
    assert ("LEAST(COUNT(DISTINCT c.customer_no), COALESCE(NULLIF(COUNT(DISTINCT CASE WHEN a.opened_dt >= '2026-11-01' THEN c.customer_no END), 0), "
            "COUNT(DISTINCT c.customer_no)))") in out


def test_conditions_that_leave_no_row_out_add_nothing():
    out, _ = Rewriter(SCHEMA).rewrite("SELECT SUM(CASE WHEN a.tp = '1' THEN a.amt ELSE a.amt2 END) AS s FROM contracts a")
    assert "LEAST" not in out
    out, _ = Rewriter(SCHEMA).rewrite("SELECT SUM(IF(a.tp = '1', a.amt, 0)) AS s, SUM(CASE a.tp WHEN '2' THEN 1 ELSE 0 END) AS t FROM contracts a")
    assert "CASE WHEN a.tp = '1' THEN a.customer_no END" in out and "CASE WHEN a.tp = '2' THEN a.customer_no END" in out
