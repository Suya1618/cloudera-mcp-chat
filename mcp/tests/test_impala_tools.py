"""The Impala tools beyond running a statement: table details, the plan of a query, and the limits on a result."""
import pytest
from starlette.testclient import TestClient

from cloudera_mcp import server as server_module
from cloudera_mcp.settings import Settings
from cloudera_mcp.tools.impala import fit, table_details

from conftest import basic
from test_server import call

# What Impala 4.5 answers to DESCRIBE FORMATTED for an Iceberg table (names changed), as (name, type, comment) rows
FORMATTED = [
    ("# col_name", "data_type", "comment"), ("", None, None),
    ("order_no", "string", "order number"), ("amount", "decimal(18,2)", None),
    ("", None, None), ("# Partition Information", None, None), ("# col_name", "data_type", "comment"), ("", None, None),
    ("order_dt", "date", "order date"),
    ("", None, None), ("# Detailed Table Information", None, None),
    ("Database:", "sales", None), ("Owner:", "admin", None), ("CreateTime:", "Wed Dec 09 13:10:52 KST 2026", None),
    ("Location:", "hdfs://nn:8020/warehouse/sales.db/orders", None), ("Table Type:", "EXTERNAL_TABLE", None),
    ("Table Parameters:", None, None),
    ("", "comment", "orders"), ("", "current-schema", "{" + "x" * 400 + "}"), ("", "current-snapshot-timestamp-ms", "1796789475627"),
    ("", "impala.lastComputeStatsTime", "1796789476"), ("", "numFiles", "1"), ("", "numRows", "14391"),
    ("", "table_type", "ICEBERG"), ("", "totalSize", "331099"), ("", "write.format.default", "parquet"),
    ("", None, None), ("# Storage Information", None, None),
    ("SerDe Library:", "org.apache.iceberg.mr.hive.HiveIcebergSerDe", None),
    ("InputFormat:", "org.apache.iceberg.mr.hive.HiveIcebergInputFormat", None), ("Compressed:", "No", None),
    ("", None, None), ("# Constraints", None, None),
]


def test_what_describe_formatted_says_becomes_one_object():
    details = table_details(FORMATTED)
    assert details["columns"] == [{"name": "order_no", "type": "string", "comment": "order number"},
                                  {"name": "amount", "type": "decimal(18,2)", "comment": None}]
    assert details["partition_columns"] == [{"name": "order_dt", "type": "date", "comment": "order date"}]
    assert (details["type"], details["iceberg"], details["file_format"], details["comment"]) == ("EXTERNAL_TABLE", True, "parquet", "orders")
    assert (details["rows"], details["files"], details["size_bytes"], details["owner"]) == (14391, 1, 331099, "admin")
    assert details["stats_computed_at"] == "2026-12-09T04:11:16Z" and details["current_snapshot_at"] == "2026-12-09T04:11:15Z"
    assert details["location"].endswith("/orders") and details["created"].startswith("Wed Dec 09")
    assert "current-schema" not in details["properties"] and details["properties"]["numRows"] == "14391"   # the long ones are left out

    plain = table_details([("# col_name", "data_type", "comment"), ("", None, None), ("a", "int", ""),
                           ("# Detailed Table Information", None, None), ("Table Type:", "MANAGED_TABLE", None),
                           ("# Storage Information", None, None), ("InputFormat:", "org.apache.hadoop.mapred.TextInputFormat", None)])
    assert (plain["iceberg"], plain["file_format"], plain["rows"], plain["partition_columns"]) == (False, "TextInputFormat", None, [])


def test_a_result_is_kept_within_what_a_client_can_take_and_says_so():
    small = {"columns": ["a"], "rows": [["x"], ["y"]], "row_count": 2, "truncated": False}
    assert fit(small, 100, 1000) is small
    long = {"columns": ["a", "b"], "rows": [["x" * 50, 1], ["y", 2]], "row_count": 2, "truncated": False}
    cut = fit(long, 10, 1000)
    assert cut["rows"][0] == ["x" * 10 + "... (50 characters)", 1] and cut["size_limited"] == {"values_cut": 1, "value_limit_chars": 10}
    assert cut["truncated"] is False and long["rows"][0][0] == "x" * 50
    many = {"columns": ["a"], "rows": [["v" * 20] for _ in range(100)], "row_count": 100, "truncated": False}
    dropped = fit(many, 100, 260)
    assert dropped["row_count"] == len(dropped["rows"]) == 10 and dropped["truncated"] is True
    assert dropped["size_limited"] == {"rows_dropped": 90, "result_limit_chars": 260}
    assert fit({"columns": ["a"], "rows": [["v" * 500]], "row_count": 1, "truncated": False}, 1000, 10)["row_count"] == 1


class TableImpala:
    """Answers the statements the tools send, and records them with the user they ran as."""

    def __init__(self):
        self.calls = []

    def run(self, user, sql, limit):
        self.calls.append((user, sql, limit))
        answer = {"columns": [], "rows": [], "row_count": 0, "truncated": False, "duration_ms": 1}
        if sql.startswith("DESCRIBE FORMATTED"):
            rows = [row for row in FORMATTED if "plain_table" not in sql or row[2] != "ICEBERG"]
            if "plain_table" in sql:
                rows = [row for row in rows if row[0] != "order_dt" and "Partition" not in str(row[0])]
            answer.update(columns=["name", "type", "comment"], rows=rows)
        elif sql.startswith("SHOW COLUMN STATS"):
            answer.update(columns=["Column", "Type", "#Distinct Values", "#Nulls"], rows=[["order_no", "STRING", 14144, 0]])
        elif sql.startswith("SHOW PARTITIONS"):
            answer.update(columns=["Partition", "Number Of Rows", "Number Of Files"], rows=[['{"order_dt":20251201}', 100, 1]])
        elif sql.startswith("DESCRIBE HISTORY"):
            answer.update(columns=["creation_time", "snapshot_id", "parent_id", "is_current_ancestor"],
                          rows=[["2026-12-09 13:11:15", "5854110591229291325", None, "TRUE"]])
        elif sql.startswith("EXPLAIN"):
            if "no_such_column" in sql:
                raise RuntimeError("AnalysisException: Could not resolve column/field reference: 'no_such_column'")
            answer.update(columns=["Explain String"], rows=[["PLAN-ROOT SINK"], ["|"], ["00:SCAN HDFS [sales.orders]"]])
        else:
            answer.update(columns=["memo"], rows=[["m" * 300], ["short"]], row_count=2)
        return answer


@pytest.fixture
def client(monkeypatch):
    for key, value in {"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa:636", "LDAP_USER_DN_PATTERN": "uid={user},cn=users,dc=x",
                       "BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw", "IMPALA_HOSTS": "impala.example",
                       "IMPALA_DATABASE": "sales", "QUERY_MAX_CELL_CHARS": "100"}.items():
        monkeypatch.setenv(key, value)
    impala = TableImpala()
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: impala)
    built = server_module.build(Settings())
    built.authenticator.ldap._bind = lambda user, password: None
    with TestClient(built.app) as http:
        http.impala = impala
        yield http


AUTH = basic("analyst", "pw-1")


def test_table_details_runs_only_the_statements_that_were_asked_for(client):
    _, details = call(client, "impala_get_table_details", {"table": "orders"}, AUTH)
    assert details["database"] == "sales" and details["iceberg"] and details["rows"] == 14391
    assert "column_stats" not in details and "partitions" not in details and "history" not in details
    assert client.impala.calls == [("analyst", "DESCRIBE FORMATTED `sales`.`orders`", 5000)]

    client.impala.calls.clear()
    _, details = call(client, "impala_get_table_details", {"table": "orders", "column_stats": True, "partitions": True, "history": True}, AUTH)
    assert details["column_stats"] == [{"Column": "order_no", "Type": "STRING", "#Distinct Values": 14144, "#Nulls": 0}]
    assert details["partitions"] == [{"Partition": '{"order_dt":20251201}', "Number Of Rows": 100, "Number Of Files": 1}]
    assert details["partitions_truncated"] is False and details["history"][0]["snapshot_id"] == "5854110591229291325"
    assert [sql.split(" `")[0] for _, sql, _ in client.impala.calls] == ["DESCRIBE FORMATTED", "SHOW COLUMN STATS", "SHOW PARTITIONS", "DESCRIBE HISTORY"]
    assert {user for user, _, _ in client.impala.calls} == {"analyst"}

    client.impala.calls.clear()
    _, details = call(client, "impala_get_table_details", {"table": "plain_table", "partitions": True, "history": True}, AUTH)
    assert details["iceberg"] is False and details["partitions"] == [] and details["history"] is None
    assert len(client.impala.calls) == 1                                  # nothing is asked that the table cannot answer
    result, _ = call(client, "impala_get_table_details", {"table": "orders; drop table x"}, AUTH)
    assert result["isError"] and len(client.impala.calls) == 1


def test_the_plan_of_a_query_is_returned_without_running_it(client):
    _, explained = call(client, "impala_explain_query", {"query": "select count(*) from sales.orders;"}, AUTH)
    assert explained == {"plan": "PLAN-ROOT SINK\n|\n00:SCAN HDFS [sales.orders]"}
    assert client.impala.calls == [("analyst", "EXPLAIN select count(*) from sales.orders", 5000)]
    result, _ = call(client, "impala_explain_query", {"query": "select no_such_column from sales.orders"}, AUTH)
    assert result["isError"] and "no_such_column" in result["content"][0]["text"]       # a wrong name shows here, at no cost
    for statement in ("show tables", "with x as (select 1) insert into t select * from x", "select 1; select 2"):
        result, _ = call(client, "impala_explain_query", {"query": statement}, AUTH)
        assert result["isError"]
    assert len(client.impala.calls) == 2


def test_a_long_value_in_a_query_result_is_cut_and_the_result_says_so(client):
    _, result = call(client, "impala_execute_query", {"query": "select memo from sales.orders"}, AUTH)
    assert result["rows"] == [["m" * 100 + "... (300 characters)"], ["short"]]
    assert result["size_limited"] == {"values_cut": 1, "value_limit_chars": 100} and result["row_count"] == 2
