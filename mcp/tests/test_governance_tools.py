"""The Ranger and Atlas tools beyond the basics. The answers below have the shape Ranger 2.4 and Atlas 2.4 give
(CDP 7.3.3), with the names changed."""
import pytest
from starlette.testclient import TestClient

from cloudera_mcp import server as server_module
from cloudera_mcp.settings import Settings
from cloudera_mcp.errors import UpstreamError
from cloudera_mcp.tools.ranger import policy_summary

from conftest import basic
from test_server import call

ROW_FILTER = {"id": 413, "isEnabled": True, "service": "cm_hive", "name": "orders by branch", "policyType": 2,
              "description": "each branch sees its own orders",
              "resources": {"database": {"values": ["sales"]}, "table": {"values": ["orders"]}},
              "rowFilterPolicyItems": [{"accesses": [{"type": "select"}], "users": ["advisor"], "groups": ["branch"], "rowFilterInfo": {"filterExpr": "office_cd = '10'"}},
                                       {"accesses": [{"type": "select"}], "users": ["planner"], "roles": ["hq_role"], "rowFilterInfo": {"filterExpr": "1=1"}}],
              "serviceType": "hive", "isDenyAllElse": False}
TABLE = {"typeName": "iceberg_table", "guid": "11111111-2222-4333-8444-555555555555", "status": "ACTIVE", "displayText": "orders",
         "attributes": {"qualifiedName": "sales.orders@cm", "name": "orders"}, "classificationNames": ["PII"], "meaningNames": []}


class Cluster:
    """Ranger and Atlas as the tools see them: records every call with the user it ran as."""

    def __init__(self):
        self.calls = []

    def request(self, method, base_url, path, user, params=None, body=None):
        self.calls.append({"method": method, "path": path, "user": user, "params": {k: v for k, v in (params or {}).items() if v not in ("", None)}, "body": body})
        if path == "service/plugins/policies":
            return {"startIndex": 0, "pageSize": 50, "totalCount": 12, "resultSize": 1, "policies": [ROW_FILTER]}
        if path.startswith("service/public/v2/api/roles/user/"):
            if not path.endswith("/analyst"):
                raise UpstreamError(403, "User does not have permission for this operation")
            return ["hq_role", "audit_role"]
        if path == "service/assets/accessAudit":
            return {"totalCount": 31, "vXAccessAudits": [{"eventTime": "2026-12-23T06:32:46Z", "requestUser": "advisor", "repoName": "cm_hive",
                                                          "resourcePath": "sales/orders", "accessType": "select", "accessResult": 0, "policyId": 7,
                                                          "clientIP": "10.0.0.9", "sessionId": "x"}]}
        if path == "service/assets/report":
            return {"totalCount": 355, "vXTrxLogs": [{"id": 1200, "createDate": "2026-12-16T02:40:02Z", "owner": "Admin", "objectClassType": 1020,
                                                      "objectId": 413, "objectName": "orders by branch", "action": "update", "transactionId": "50593958841369453"}]}
        if path.startswith("service/assets/report/"):
            return {"totalCount": 1, "vXTrxLogs": [{"createDate": "2026-12-16T02:40:02Z", "owner": "Admin", "objectName": "orders by branch", "action": "update",
                                                    "attributeName": "Policy Items", "previousValue": "[]", "newValue": "[{...}]", "sessionId": "x"}]}
        if path == "api/atlas/v2/search/basic":
            wanted = (body or {}).get("typeName")
            start = ((body or {}).get("entityFilters") or {}).get("attributeValue", "")
            return {"entities": [TABLE]} if wanted == "iceberg_table" and start == "sales.orders@" else {"approximateCount": 0}
        if path.endswith("/audit"):
            return [{"entityId": TABLE["guid"], "timestamp": 1797063215683, "user": "steward", "action": "CLASSIFICATION_ADD",
                     "details": "Added classification: " + "x" * 900}]
        if path.startswith("api/atlas/v2/lineage/"):
            return {"baseEntityGuid": TABLE["guid"], "guidEntityMap": {TABLE["guid"]: TABLE}, "relations": [{"fromEntityId": "a", "toEntityId": TABLE["guid"]}]}
        if path.startswith("api/atlas/v2/glossary/term/"):
            return {"guid": "66666666-7777-4888-9999-000000000000", "name": "net sales", "qualifiedName": "net sales@Business",
                    "shortDescription": "sales after returns", "longDescription": "formula: sum(amount) - sum(returned)",
                    "categories": [{"categoryGuid": "c1", "displayText": "metrics"}], "synonyms": [{"termGuid": "t2", "displayText": "revenue"}],
                    "assignedEntities": [{"guid": TABLE["guid"], "typeName": "iceberg_table", "displayText": "orders"}]}
        if path.startswith("api/atlas/v2/entity/guid/"):
            return {"entity": {"guid": path.rsplit("/", 1)[-1], "typeName": "iceberg_table", "attributes": {"name": "orders"}}}
        return None


@pytest.fixture
def client(monkeypatch):
    for key, value in {"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa:636", "LDAP_USER_DN_PATTERN": "uid={user},cn=users,dc=x",
                       "BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw", "IMPALA_DATABASE": "sales",
                       "RANGER_URL": "https://ranger.example:6182", "ATLAS_URL": "https://atlas.example:31443"}.items():
        monkeypatch.setenv(key, value)
    cluster = Cluster()
    monkeypatch.setattr(server_module, "ClusterHttp", lambda settings, kerberos: cluster)
    built = server_module.build(Settings())
    built.authenticator.ldap._bind = lambda user, password: None
    with TestClient(built.app) as http:
        http.cluster = cluster
        yield http


AUTH = basic("analyst", "pw-1")


def last(client) -> dict:
    return client.cluster.calls[-1]


def test_a_policy_summary_says_whom_the_policy_names():
    summary = policy_summary(ROW_FILTER)
    assert (summary["type"], summary["items"], summary["description"]) == ("row_filter", 2, "each branch sees its own orders")
    assert (summary["users"], summary["groups"], summary["roles"]) == (["advisor", "planner"], ["branch"], ["hq_role"])
    assert summary["resources"] == {"database": ["sales"], "table": ["orders"]}


def test_policies_are_searched_in_all_services_or_one_with_the_total_and_paging(client):
    _, found = call(client, "ranger_search_policies", {"policy_type": "row_filter", "group": "branch", "tag": "PII", "limit": 20, "offset": 40}, AUTH)
    assert found["total"] == 12 and found["offset"] == 40 and found["service"] is None and found["policies"][0]["id"] == 413
    assert last(client)["path"] == "service/plugins/policies" and last(client)["user"] == "analyst"
    assert last(client)["params"] == {"policyType": 2, "group": "branch", "resource:tag": "PII", "pageSize": 20, "startIndex": 40}
    _, found = call(client, "ranger_search_policies", {"service_name": "cm_hive", "database": "sales", "table": "orders", "user": "advisor",
                                                       "name_contains": "branch", "policy_type": "access"}, AUTH)
    assert found["service"] == "cm_hive"
    assert last(client)["params"] == {"serviceName": "cm_hive", "policyNamePartial": "branch", "resource:database": "sales", "resource:table": "orders",
                                      "user": "advisor", "policyType": 0, "pageSize": 50, "startIndex": 0}      # 0 (access) is sent, not dropped
    before = len(client.cluster.calls)
    for bad in ({"policy_type": "deny"}, {"service_name": "cm_hive/../x"}):
        result, _ = call(client, "ranger_search_policies", bad, AUTH)
        assert result["isError"]
    assert len(client.cluster.calls) == before


def test_roles_are_looked_up_for_the_caller_unless_another_user_is_named(client):
    _, mine = call(client, "ranger_get_user_roles", {}, AUTH)
    assert mine == {"user": "analyst", "roles": ["audit_role", "hq_role"]} and last(client)["path"].endswith("/roles/user/analyst")
    result, _ = call(client, "ranger_get_user_roles", {"user": "advisor"}, AUTH)
    assert result["isError"] and "HTTP 403" in result["content"][0]["text"]            # Ranger decides who may look at others
    result, _ = call(client, "ranger_get_user_roles", {"user": "a/b"}, AUTH)
    assert result["isError"] and last(client)["path"].endswith("/roles/user/advisor")   # never sent


def test_access_audits_take_a_table_an_action_and_a_page(client):
    _, audits = call(client, "ranger_search_access_audits", {"resource": "sales.orders", "access_type": "select", "access_result": "denied",
                                                             "exclude_service_users": True, "start_date": "2026-12-01", "limit": 1, "offset": 5}, AUTH)
    assert audits["total"] == 31 and audits["audits"][0]["requestUser"] == "advisor" and "sessionId" not in audits["audits"][0]
    assert last(client)["params"] == {"accessResult": "0", "startDate": "12/01/2026", "resourcePath": "sales/orders", "accessType": "select",
                                      "excludeServiceUser": "true", "pageSize": 1, "startIndex": 5, "sortBy": "eventTime", "sortType": "desc"}
    before = len(client.cluster.calls)
    for not_a_day in ("12/01/2026", "2026-13-01", "20261201", "2026-12-1"):   # Ranger's own form is not what a caller writes
        result, _ = call(client, "ranger_search_access_audits", {"start_date": not_a_day}, AUTH)
        assert result["isError"] and "YYYY-MM-DD" in result["content"][0]["text"] and len(client.cluster.calls) == before
    call(client, "ranger_search_access_audits", {"user": "advisor", "end_date": "2026-12-31"}, AUTH)
    assert last(client)["params"]["requestUser"] == "advisor" and last(client)["params"]["endDate"] == "12/31/2026"


def test_changes_in_ranger_are_listed_and_one_can_be_opened(client):
    _, changes = call(client, "ranger_search_changes", {"action": "update", "changed_by": "Admin", "start_date": "2026-12-01"}, AUTH)
    assert changes["total"] == 355
    assert changes["changes"] == [{"time": "2026-12-16T02:40:02Z", "changed_by": "Admin", "action": "update", "object_type": "policy",
                                   "object_id": 413, "object_name": "orders by branch", "transaction_id": "50593958841369453"}]
    assert last(client)["path"] == "service/assets/report"
    assert last(client)["params"] == {"objectClassType": 1020, "action": "update", "owner": "Admin", "startDate": "12/01/2026",
                                      "pageSize": 50, "startIndex": 0, "sortBy": "createDate", "sortType": "desc"}
    _, detail = call(client, "ranger_search_changes", {"transaction_id": "50593958841369453"}, AUTH)
    assert last(client)["path"] == "service/assets/report/50593958841369453"
    assert detail["changes"] == [{"createDate": "2026-12-16T02:40:02Z", "owner": "Admin", "objectName": "orders by branch", "action": "update",
                                  "attributeName": "Policy Items", "previousValue": "[]", "newValue": "[{...}]"}]
    call(client, "ranger_search_changes", {"transaction_id": "-5590249094688452858"}, AUTH)       # Ranger hands out negative numbers too
    assert last(client)["path"] == "service/assets/report/-5590249094688452858"
    call(client, "ranger_search_changes", {"object_type": ""}, AUTH)
    assert "objectClassType" not in last(client)["params"]
    before = len(client.cluster.calls)
    for bad in ({"object_type": "zone"}, {"action": "purge"}, {"transaction_id": "1 or 1"}, {"transaction_id": "-"}, {"transaction_id": "1/../2"}):
        result, _ = call(client, "ranger_search_changes", bad, AUTH)
        assert result["isError"]
    assert len(client.cluster.calls) == before


def test_a_table_is_found_in_atlas_by_its_name_whatever_type_it_was_registered_as(client):
    _, lineage = call(client, "atlas_get_lineage", {"table": "orders", "direction": "input", "depth": 2}, AUTH)
    assert lineage["base_guid"] == TABLE["guid"] and lineage["relations"] == [{"from": "a", "to": TABLE["guid"]}]
    searched = [made for made in client.cluster.calls if made["path"] == "api/atlas/v2/search/basic"]
    assert [made["body"]["typeName"] for made in searched] == ["iceberg_table"]                    # the first configured type that has it
    assert searched[0]["body"]["entityFilters"] == {"attributeName": "qualifiedName", "operator": "startsWith", "attributeValue": "sales.orders@"}
    assert last(client)["path"] == f"api/atlas/v2/lineage/{TABLE['guid']}" and last(client)["params"] == {"direction": "INPUT", "depth": 2}

    _, entity = call(client, "atlas_get_entity", {"table": "ORDERS", "database": "sales"}, AUTH)
    assert entity["guid"] == TABLE["guid"]
    result, _ = call(client, "atlas_get_entity", {"table": "missing_table"}, AUTH)
    assert result["isError"] and "Atlas has no table sales.missing_table (looked for: iceberg_table, hive_table)" in result["content"][0]["text"]
    for bad in ({}, {"table": "a; b"}):
        result, _ = call(client, "atlas_get_lineage", bad, AUTH)
        assert result["isError"]


def test_the_change_history_of_an_entity_and_a_glossary_term_in_full(client):
    _, audit = call(client, "atlas_get_entity_audit", {"table": "orders", "limit": 5}, AUTH)
    assert last(client)["path"] == f"api/atlas/v2/entity/{TABLE['guid']}/audit" and last(client)["params"] == {"count": 5}
    (event,) = audit["events"]
    assert (event["time"], event["user"], event["action"]) == ("2026-12-12T08:13:35Z", "steward", "CLASSIFICATION_ADD") and len(event["details"]) == 500

    _, term = call(client, "atlas_get_glossary_term", {"term_guid": "66666666-7777-4888-9999-000000000000"}, AUTH)
    assert term["name"] == "net sales" and term["definition"].startswith("formula:") and term["categories"] == ["metrics"]
    assert term["related"] == {"synonyms": ["revenue"]} and term["assigned_total"] == 1
    assert term["assigned_entities"] == [{"guid": TABLE["guid"], "type": "iceberg_table", "name": "orders"}]
    assert {made["user"] for made in client.cluster.calls} == {"analyst"}
