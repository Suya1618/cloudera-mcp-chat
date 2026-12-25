"""A made-up cluster for the examples in the tool reference.

It holds a database `sales` with two tables, the Ranger policy on one of them, their entries in the Atlas catalog
with a small glossary, and two search indices. tools.py runs every tool against it once (CALLS, at the end) and
prints what came back. An example is therefore what the tool's own code returns: the values are invented here, the
fields and their nesting are the real ones.

The answers below have the form the services give (Impala 4.5, Ranger 2.4, Atlas 2.4, OpenSearch 2), cut down to a
few records. A question the examples do not ask is an error, so a tool that starts asking something else is noticed.
"""
from __future__ import annotations

USER = "analyst"
DATABASE = "sales"

# ── Impala ──────────────────────────────────────────────────────────────────────────────────
COLUMNS = [["order_no", "string", "order number"], ["customer_no", "string", "who placed the order"],
           ["region", "string", "sales region"], ["amount", "decimal(18,2)", "order amount"], ["order_dt", "date", "order date"]]
# DESCRIBE FORMATTED, for an Iceberg table: (name, type, comment) rows in sections
FORMATTED = [
    ["# col_name", "data_type", "comment"], ["", None, None],
    *COLUMNS[:4],
    ["", None, None], ["# Partition Information", None, None], ["# col_name", "data_type", "comment"], ["", None, None],
    COLUMNS[4],
    ["", None, None], ["# Detailed Table Information", None, None],
    ["Database:", "sales", None], ["Owner:", "etl", None], ["CreateTime:", "Wed Dec 09 13:10:52 UTC 2026", None],
    ["Location:", "hdfs://ns1/warehouse/tablespace/external/hive/sales.db/orders", None], ["Table Type:", "EXTERNAL_TABLE", None],
    ["Table Parameters:", None, None],
    ["", "comment", "one row per order"], ["", "current-snapshot-timestamp-ms", "1796789475627"],
    ["", "impala.lastComputeStatsTime", "1796789476"], ["", "numFiles", "12"], ["", "numRows", "14391"],
    ["", "table_type", "ICEBERG"], ["", "totalSize", "331099"], ["", "write.format.default", "parquet"],
    ["", None, None], ["# Storage Information", None, None],
    ["SerDe Library:", "org.apache.iceberg.mr.hive.HiveIcebergSerDe", None],
    ["InputFormat:", "org.apache.iceberg.mr.hive.HiveIcebergInputFormat", None], ["Compressed:", "No", None],
]
PLAN = """Max Per-Host Resource Reservation: Memory=3.94MB Threads=4
Per-Host Resource Estimates: Memory=58MB

PLAN-ROOT SINK
|
04:EXCHANGE [UNPARTITIONED]
|
03:AGGREGATE [FINALIZE]
|  output: sum:merge(amount)
|  group by: region
|  row-size=28B cardinality=4
|
02:EXCHANGE [HASH(region)]
|
01:AGGREGATE [STREAMING]
|  output: sum(amount)
|  group by: region
|  row-size=28B cardinality=4
|
00:SCAN HDFS [sales.orders]
   HDFS partitions=1/1 files=12 size=323.34KB
   row-size=28B cardinality=14.39K"""
STATEMENTS = [   # (how the statement starts, the columns of the answer, its rows)
    ("SHOW DATABASES", ["name", "comment"], [["default", "Default Hive database"], ["sales", "orders and customers"]]),
    ("SHOW TABLES IN `sales`", ["name"], [["customers"], ["orders"]]),
    ("DESCRIBE FORMATTED `sales`.`orders`", ["name", "type", "comment"], FORMATTED),
    ("DESCRIBE `sales`.`orders`", ["name", "type", "comment"], COLUMNS),
    ("EXPLAIN SELECT region, sum(amount)", ["Explain String"], [[line] for line in PLAN.split("\n")]),
    ("SELECT region, count(*) AS orders", ["region", "orders", "amount"],
     [["east", 5210, "1843200.50"], ["west", 4875, "1620045.00"], ["north", 4306, "1198730.25"]]),
]


class Impala:
    def run(self, user: str, statement: str, limit: int) -> dict:
        for start, columns, rows in STATEMENTS:
            if statement.startswith(start):
                kept = [list(row) for row in rows[:limit]]
                return {"columns": columns, "rows": kept, "row_count": len(kept), "truncated": len(rows) > limit, "duration_ms": 412}
        raise LookupError(f"the example cluster has no answer to: {statement}")


# ── Ranger ──────────────────────────────────────────────────────────────────────────────────
POLICY = {
    "id": 413, "guid": "0d6c3a52-7e1b-4f0a-9c38-5b2e8a1d4f67", "isEnabled": True, "version": 3, "service": "cm_hive", "serviceType": "hive",
    "name": "orders by region", "policyType": 2, "policyPriority": 0, "description": "each sales team sees the orders of its region",
    "isAuditEnabled": True,
    "resources": {"database": {"values": ["sales"], "isExcludes": False, "isRecursive": False},
                  "table": {"values": ["orders"], "isExcludes": False, "isRecursive": False}},
    "policyItems": [], "denyPolicyItems": [], "allowExceptions": [], "denyExceptions": [], "dataMaskPolicyItems": [],
    "rowFilterPolicyItems": [
        {"accesses": [{"type": "select", "isAllowed": True}], "users": ["analyst"], "groups": ["sales_east"], "roles": [],
         "conditions": [], "delegateAdmin": False, "rowFilterInfo": {"filterExpr": "region = 'east'"}},
        {"accesses": [{"type": "select", "isAllowed": True}], "users": [], "groups": [], "roles": ["sales_hq"],
         "conditions": [], "delegateAdmin": False, "rowFilterInfo": {"filterExpr": "1=1"}}],
    "options": {}, "validitySchedules": [], "policyLabels": [], "zoneName": "", "isDenyAllElse": False}
RANGER = {
    "service/public/v2/api/service-headers": [{"id": 3, "name": "cm_hive", "type": "hive", "isEnabled": True},
                                              {"id": 5, "name": "cm_atlas", "type": "atlas", "isEnabled": True}],
    "service/plugins/policies": {"startIndex": 0, "pageSize": 50, "totalCount": 1, "resultSize": 1, "policies": [POLICY]},
    "service/public/v2/api/policy/413": POLICY,
    "service/public/v2/api/roles/user/analyst": ["sales_readers", "audit_readers"],
    "service/assets/accessAudit": {"startIndex": 0, "pageSize": 2, "totalCount": 31, "vXAccessAudits": [
        {"id": 90211, "eventTime": "2026-12-23T06:32:46Z", "requestUser": "intern", "repoName": "cm_hive", "repoType": 3,
         "resourcePath": "sales/customers/phone", "resourceType": "@column", "accessType": "select", "accessResult": 0, "policyId": -1,
         "clientIP": "10.0.0.9", "aclEnforcer": "ranger-acl", "requestData": "select phone from sales.customers limit 10", "sessionId": "5c4e"},
        {"id": 90187, "eventTime": "2026-12-22T01:15:03Z", "requestUser": "intern", "repoName": "cm_hive", "repoType": 3,
         "resourcePath": "sales/orders", "resourceType": "@table", "accessType": "update", "accessResult": 0, "policyId": -1,
         "clientIP": "10.0.0.9", "aclEnforcer": "ranger-acl", "requestData": "update sales.orders set amount = 0", "sessionId": "5c1b"}]},
    "service/assets/report": {"startIndex": 0, "pageSize": 2, "totalCount": 355, "vXTrxLogs": [
        {"id": 1200, "createDate": "2026-12-16T02:40:02Z", "owner": "admin", "objectClassType": 1020, "objectId": 413,
         "objectName": "orders by region", "action": "update", "transactionId": "50593958841369453"},
        {"id": 1187, "createDate": "2026-12-09T07:12:44Z", "owner": "admin", "objectClassType": 1020, "objectId": 413,
         "objectName": "orders by region", "action": "create", "transactionId": "50593958841361020"}]},
}

# ── Atlas ───────────────────────────────────────────────────────────────────────────────────
ORDERS, CUSTOMERS = "c6dee52e-55c2-4626-b99c-25491ccd7f93", "7b1f0d3a-9c44-4d0e-8a61-2f5e7c9b1a20"
RAW_ORDERS, LOAD = "0e9a4c7d-13f2-4b8e-a5d6-91c3b7e2f804", "5d2c8e1f-7a3b-4c9d-b0e6-4f1a2b3c4d5e"
GLOSSARY, METRICS = "2f9b6f0e-4f1d-4a7b-9d3e-6c5a1b2e8f10", "b8d1e2f3-0a4c-4e6b-9f7d-1c2b3a4d5e6f"
NET_SALES, ACTIVE_CUSTOMER = "941458b3-d1e2-40ad-af45-bd58ae980564", "3a7c5e9b-2d4f-4b6a-8c1e-0f9d8e7c6b5a"


def header(guid: str, type_name: str, name: str, qualified_name: str, classifications=(), terms=()) -> dict:
    """An entity as a search or a lineage graph lists it."""
    return {"typeName": type_name, "guid": guid, "status": "ACTIVE", "displayText": name,
            "attributes": {"name": name, "qualifiedName": qualified_name}, "classificationNames": list(classifications), "meaningNames": list(terms)}


def column(guid: str, table_guid: str, position: int, name: str, type_name: str, comment: str, classifications=(), terms=()) -> dict:
    return {"typeName": "iceberg_column", "guid": guid, "status": "ACTIVE",
            "attributes": {"name": name, "type": type_name, "comment": comment, "position": position},
            "classifications": [{"typeName": tag, "entityGuid": guid, "entityStatus": "ACTIVE", "propagate": True} for tag in classifications],
            "relationshipAttributes": {"table": {"guid": table_guid, "typeName": "iceberg_table"},
                                       "meanings": [{"guid": term, "typeName": "AtlasGlossaryTerm", "displayText": shown, "relationshipStatus": "ACTIVE"}
                                                    for term, shown in terms]}}


def table(guid: str, name: str, comment: str, columns: list[dict], classifications=(), terms=()) -> dict:
    """An entity in full, as Atlas gives one that is asked for by its guid."""
    return {"typeName": "iceberg_table", "guid": guid, "status": "ACTIVE", "createdBy": "etl", "updatedBy": "steward",
            "createTime": 1796789452000, "updateTime": 1797063215683, "version": 0,
            "attributes": {"name": name, "qualifiedName": f"sales.{name}@cm", "comment": comment, "description": None, "owner": "etl",
                           "columns": [{"guid": c["guid"], "typeName": "iceberg_column"} for c in columns]},
            "classifications": [{"typeName": tag, "entityGuid": guid, "entityStatus": "ACTIVE", "propagate": True} for tag in classifications],
            "meanings": [{"termGuid": term, "displayText": shown, "relationGuid": f"{term[:8]}-rel"} for term, shown in terms],
            "relationshipAttributes": {"columns": [{"guid": c["guid"], "typeName": "iceberg_column", "displayText": c["attributes"]["name"]} for c in columns]},
            "labels": []}


ORDER_COLUMNS = [column(f"a1000000-0000-4000-8000-00000000000{i}", ORDERS, i, name, kind, comment, terms=terms) for i, (name, kind, comment, terms) in enumerate([
    ("order_no", "string", "order number", ()), ("customer_no", "string", "who placed the order", ()), ("region", "string", "sales region", ()),
    ("amount", "decimal(18,2)", "order amount", [(NET_SALES, "net sales")]), ("order_dt", "date", "order date", ())])]
CUSTOMER_COLUMNS = [column(f"a2000000-0000-4000-8000-00000000000{i}", CUSTOMERS, i, name, kind, comment, tags) for i, (name, kind, comment, tags) in enumerate([
    ("customer_no", "string", "customer number", ()), ("name", "string", "customer name", ["PII"]), ("phone", "string", "phone number", ["PII"]),
    ("joined_dt", "date", "day the customer joined", ())])]
TABLES = {ORDERS: table(ORDERS, "orders", "one row per order", ORDER_COLUMNS, ["FINANCE"], [(NET_SALES, "net sales")]),
          CUSTOMERS: table(CUSTOMERS, "customers", "one row per customer", CUSTOMER_COLUMNS, ["PII"], [(ACTIVE_CUSTOMER, "active customer")])}
HEADERS = {ORDERS: header(ORDERS, "iceberg_table", "orders", "sales.orders@cm", ["FINANCE"], ["net sales"]),
           CUSTOMERS: header(CUSTOMERS, "iceberg_table", "customers", "sales.customers@cm", ["PII"], ["active customer"]),
           RAW_ORDERS: header(RAW_ORDERS, "hive_table", "orders_raw", "staging.orders_raw@cm"),
           LOAD: header(LOAD, "hive_process", "load sales.orders", "sales.orders@cm:1796789452000")}
TERMS = {
    NET_SALES: {"guid": NET_SALES, "qualifiedName": "net sales@Business", "name": "net sales", "shortDescription": "sales after returns",
                "longDescription": "formula: sum(amount) - sum(returned_amount)\nfilter: orders that were not cancelled",
                "anchor": {"glossaryGuid": GLOSSARY, "relationGuid": "2f9b6f0e-anchor-1"},
                "categories": [{"categoryGuid": METRICS, "displayText": "metrics"}], "classifications": [],
                "synonyms": [{"termGuid": "6e0f1a2b-3c4d-4e5f-8a9b-0c1d2e3f4a5b", "displayText": "revenue"}],
                "assignedEntities": [{"guid": ORDERS, "typeName": "iceberg_table", "displayText": "orders"},
                                     {"guid": ORDER_COLUMNS[3]["guid"], "typeName": "iceberg_column", "displayText": "amount"}]},
    ACTIVE_CUSTOMER: {"guid": ACTIVE_CUSTOMER, "qualifiedName": "active customer@Business", "name": "active customer",
                      "shortDescription": "a customer with an order in the last 12 months",
                      "longDescription": "rule: at least one order with order_dt in the last 12 months",
                      "anchor": {"glossaryGuid": GLOSSARY, "relationGuid": "2f9b6f0e-anchor-2"}, "categories": [], "classifications": [],
                      "assignedEntities": [{"guid": CUSTOMERS, "typeName": "iceberg_table", "displayText": "customers"}]},
}
ATLAS = {
    "api/atlas/v2/glossary": [{"guid": GLOSSARY, "qualifiedName": "Business", "name": "Business", "shortDescription": "the words the sales teams use",
                               "terms": [{"termGuid": guid, "displayText": term["name"]} for guid, term in TERMS.items()],
                               "categories": [{"categoryGuid": METRICS, "displayText": "metrics"}]}],
    f"api/atlas/v2/glossary/{GLOSSARY}/detailed": {
        "guid": GLOSSARY, "qualifiedName": "Business", "name": "Business", "shortDescription": "the words the sales teams use", "termInfo": TERMS,
        "categoryInfo": {METRICS: {"guid": METRICS, "name": "metrics", "terms": [{"termGuid": NET_SALES, "displayText": "net sales"}]}}},
    f"api/atlas/v2/glossary/{GLOSSARY}/terms": list(TERMS.values()),
    f"api/atlas/v2/glossary/term/{NET_SALES}": TERMS[NET_SALES],
    "api/atlas/v2/entity/bulk": {"entities": list(TABLES.values()), "referredEntities": {c["guid"]: c for c in ORDER_COLUMNS + CUSTOMER_COLUMNS}},
    f"api/atlas/v2/entity/guid/{CUSTOMERS}": {"entity": TABLES[CUSTOMERS], "referredEntities": {}},
    f"api/atlas/v2/lineage/{ORDERS}": {
        "baseEntityGuid": ORDERS, "lineageDirection": "INPUT", "lineageDepth": 1, "guidEntityMap": {guid: HEADERS[guid] for guid in (ORDERS, LOAD, RAW_ORDERS)},
        "relations": [{"fromEntityId": RAW_ORDERS, "toEntityId": LOAD, "relationshipId": "4c1d7a90-rel-1"},
                      {"fromEntityId": LOAD, "toEntityId": ORDERS, "relationshipId": "4c1d7a90-rel-2"}]},
    f"api/atlas/v2/entity/{CUSTOMERS}/audit": [
        {"entityId": CUSTOMERS, "timestamp": 1797063215683, "user": "steward", "action": "CLASSIFICATION_ADD",
         "details": 'Added classification: {"typeName":"PII","propagate":true}', "eventKey": f"{CUSTOMERS}:1797063215683:0", "type": "ENTITY_AUDIT_V2"},
        {"entityId": CUSTOMERS, "timestamp": 1796789452000, "user": "etl", "action": "ENTITY_CREATE",
         "details": 'Created: {"typeName":"iceberg_table","attributes":{"qualifiedName":"sales.customers@cm","name":"customers"}}',
         "eventKey": f"{CUSTOMERS}:1796789452000:0", "type": "ENTITY_AUDIT_V2"}],
    "api/atlas/v2/types/typedefs/headers": [{"guid": "d0a1b2c3-0000-4000-8000-000000000001", "name": "PII", "category": "CLASSIFICATION"},
                                            {"guid": "d0a1b2c3-0000-4000-8000-000000000002", "name": "FINANCE", "category": "CLASSIFICATION"}],
}


def search_the_catalog(body: dict) -> dict:
    """Atlas's basic search over the four entities above: by type, by classification, by how the qualified name starts."""
    start = ((body.get("entityFilters") or {}).get("attributeValue") or "").lower()
    found = [entity for entity in HEADERS.values()
             if (not body.get("typeName") or entity["typeName"] == body["typeName"])
             and (not body.get("classification") or body["classification"] in entity["classificationNames"])
             and (not body.get("query") or body["query"].lower() in entity["displayText"])
             and entity["attributes"]["qualifiedName"].lower().startswith(start)]
    return {"queryType": "BASIC", "approximateCount": len(found), **({"entities": found} if found else {})}


class Http:
    """Ranger and Atlas, as the tools ask them."""

    def request(self, method: str, base_url: str, path: str, user: str, params: dict | None = None, body=None):
        if path == "api/atlas/v2/search/basic":
            return search_the_catalog(body or {})
        for answers in (RANGER, ATLAS):
            if path in answers:
                return answers[path]
        raise LookupError(f"the example cluster has no answer to: {method} {path}")


# ── Semantic Search ─────────────────────────────────────────────────────────────────────────
SEARCH = {
    ("GET", "_resolve/index/*"): {"indices": [{"name": name, "attributes": ["open"]} for name in ("docs-handbook", "docs-policies", "security-auditlog-2026.12.24")],
                                  "aliases": [], "data_streams": []},
    ("GET", "*/_stats/docs"): {"indices": {"docs-handbook": {"primaries": {"docs": {"count": 1250, "deleted": 3}}},
                                           "docs-policies": {"primaries": {"docs": {"count": 86, "deleted": 0}}},
                                           "security-auditlog-2026.12.24": {"primaries": {"docs": {"count": 40211, "deleted": 0}}}}},
    ("GET", "docs-handbook/_mapping"): {"docs-handbook": {"mappings": {"properties": {
        "title": {"type": "text"}, "content": {"type": "text"}, "updated": {"type": "date"},
        "owner": {"properties": {"team": {"type": "keyword"}}},
        "embedding": {"type": "knn_vector", "dimension": 768, "method": {"name": "hnsw", "engine": "lucene"}}}}}},
    ("POST", "docs-handbook/_search"): {"took": 12, "timed_out": False, "hits": {"total": {"value": 37, "relation": "eq"}, "max_score": 4.21, "hits": [
        {"_index": "docs-handbook", "_id": "hb-0042", "_score": 4.21,
         "_source": {"title": "Annual leave", "content": "Employees take 15 days of annual leave a year. Leave is requested a week ahead.",
                     "updated": "2026-03-02", "owner": {"team": "people"}, "embedding": [0.0125] * 768}},
        {"_index": "docs-handbook", "_id": "hb-0107", "_score": 2.87,
         "_source": {"title": "Parental leave", "content": "Parental leave is taken in one block or in two.",
                     "updated": "2026-06-18", "owner": {"team": "people"}, "embedding": [0.0098] * 768}}]}},
    ("POST", "docs-handbook/_count"): {"count": 37, "_shards": {"total": 1, "successful": 1, "skipped": 0, "failed": 0}},
}


class Search:
    def request(self, method: str, path: str, params: dict | None = None, body=None):
        if (method, path) not in SEARCH:
            raise LookupError(f"the example cluster has no answer to: {method} {path}")
        return SEARCH[(method, path)]


# ── one call of every tool ──────────────────────────────────────────────────────────────────
ANNUAL_LEAVE = {"match": {"content": "annual leave"}}
CALLS: dict[str, dict] = {
    "whoami": {},
    "impala_list_databases": {},
    "impala_list_tables": {"database": "sales"},
    "impala_describe_table": {"table": "orders"},
    "impala_execute_query": {"query": "SELECT region, count(*) AS orders, sum(amount) AS amount FROM sales.orders "
                                      "WHERE order_dt >= '2026-01-01' GROUP BY region ORDER BY amount DESC", "limit": 10},
    "impala_explain_query": {"query": "SELECT region, sum(amount) FROM sales.orders GROUP BY region"},
    "impala_get_table_details": {"table": "orders"},
    "ranger_list_services": {},
    "ranger_search_policies": {"database": "sales", "policy_type": "row_filter"},
    "ranger_get_policy": {"policy_id": 413},
    "ranger_get_user_roles": {},
    "ranger_search_access_audits": {"access_result": "denied", "start_date": "2026-12-01", "limit": 2},
    "ranger_search_changes": {"object_type": "policy", "limit": 2},
    "atlas_get_ontology": {},
    "atlas_search_entities": {"classification": "PII"},
    "atlas_get_entity": {"table": "customers"},
    "atlas_get_lineage": {"table": "orders", "direction": "INPUT", "depth": 1},
    "atlas_get_entity_audit": {"table": "customers", "limit": 2},
    "atlas_list_classifications": {},
    "atlas_list_glossaries": {},
    "atlas_list_glossary_terms": {"glossary_guid": GLOSSARY},
    "atlas_get_glossary_term": {"term_guid": NET_SALES},
    "semantic_search_list_indices": {},
    "semantic_search_describe_index": {"index": "docs-handbook"},
    "semantic_search_query_documents": {"index": "docs-handbook", "query": ANNUAL_LEAVE, "limit": 2},
    "semantic_search_count_documents": {"index": "docs-handbook", "query": ANNUAL_LEAVE},
}
