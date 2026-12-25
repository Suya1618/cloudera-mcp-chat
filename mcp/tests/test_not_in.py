from cloudera_mcp.sql import not_in

NOT_IN_QUERY = ("SELECT COUNT(*) AS `고객수` FROM ( SELECT DISTINCT a.customer_no FROM sales.contracts a INNER JOIN sales.customers c "
       "ON a.customer_no = c.customer_no WHERE a.contract_status = '10' ) nc WHERE nc.customer_no NOT IN ( SELECT a2.customer_no FROM sales.contracts a2 "
       "INNER JOIN sales.orders o ON a2.contract_no = o.contract_no INNER JOIN sales.payments e ON o.order_no = e.order_no "
       "WHERE e.payment_status = '10' AND e.paid_dt BETWEEN '2026-09-01' AND '2026-11-30' )")


def never(_):
    raise AssertionError("no probe should run")


def test_a_statement_without_the_construct_is_returned_as_it_was_written():
    for sql in ("SELECT SUM(paid_amount) FROM sales.payments WHERE payment_status = '10'",
                "SELECT 1 FROM t WHERE x NOT IN ('20', '90')",
                "SELECT 1 FROM t WHERE x IN (SELECT y FROM u)",
                "SELECT COUNT(*) FROM t c WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.k = c.k)"):
        assert not_in.guard(sql, never) == (sql, [])


def test_a_list_without_empty_values_runs_as_written():
    probes = []
    sql, changed = not_in.guard(NOT_IN_QUERY, lambda p: probes.append(p) or False)
    assert sql == NOT_IN_QUERY and changed == [] and len(probes) == 1
    assert "IS NULL LIMIT 1" in probes[0] and "a2.customer_no" in probes[0]


def test_a_list_with_an_empty_value_is_run_without_it_and_nothing_else_changes():
    sql, changed = not_in.guard(NOT_IN_QUERY, lambda p: True)
    assert len(changed) == 1
    assert "NOT `sc_nn`.`customer_no` IS NULL" in sql or "`sc_nn`.`customer_no` IS NOT NULL" in sql
    # the list itself is kept whole inside the wrapper, and the outer conditions are untouched
    assert "e.paid_dt BETWEEN '2026-09-01' AND '2026-11-30'" in sql and "a.contract_status = '10'" in sql
    assert "NOT nc.customer_no IN (SELECT `sc_nn`.`customer_no` FROM (SELECT a2.customer_no" in sql


def test_forms_it_does_not_fully_understand_are_left_alone():
    for sql in ("SELECT 1 FROM t c WHERE c.k NOT IN (SELECT u.k FROM u WHERE u.b = c.b)",      # refers to the outer row
                "SELECT 1 FROM t WHERE (a, b) NOT IN (SELECT x, y FROM u)",                  # two columns
                "SELECT 1 FROM t WHERE a NOT IN (SELECT * FROM u)",                          # unnamed column
                "SELECT 1 FROM t WHERE a NOT IN (SELECT x FROM u UNION SELECT y FROM v)",    # not a single SELECT
                "this is not sql"):
        assert not_in.guard(sql, never) == (sql, [])


def test_a_probe_that_fails_leaves_the_statement_as_written():
    def broken(_):
        raise RuntimeError("impala said no")
    assert not_in.guard(NOT_IN_QUERY, broken) == (NOT_IN_QUERY, [])


def test_an_aggregated_list_keeps_its_own_conditions():
    sql = "SELECT COUNT(*) FROM customers c WHERE c.customer_no NOT IN (SELECT a.customer_no FROM contracts a GROUP BY a.customer_no HAVING COUNT(*) > 3)"
    out, changed = not_in.guard(sql, lambda p: True)
    assert changed and "HAVING COUNT(*) > 3" in out and "GROUP BY a.customer_no" in out
