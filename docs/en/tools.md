<!-- Generated from the code by mcp/docgen/tools.py. Do not edit this page: change the tool (mcp/src/cloudera_mcp/tools/), then run the script. -->

# Tool reference

English | [한국어](../ko/tools.md)

The server offers 26 tools. All of them read; none writes.

- Every tool runs as the signed-in user. What comes back is what the cluster lets that user see: Ranger decides, not this server.
- A service that is not configured offers no tools. `DISABLED_TOOLS` switches off single tools.
- A result is a JSON object. The tables below name its fields.
- An error is a sentence. When this server refuses a call the sentence ends with `refused[code]: text`: see [Notices and refusals](#codes). When a cluster service refuses, the sentence starts with its HTTP status, for example `HTTP 403: ...`.
- The descriptions below are the ones an AI client reads when it chooses a tool.
- Every tool has an example: the arguments of one call and what came back. It was made by running the tool's code against a made-up cluster (a database `sales`), so the fields and their nesting are what the server returns. The values are invented.

| Service | Tools | Offered when |
|---|---|---|
| [Server](#server) | [`whoami`](#whoami) | always |
| [Impala](#impala) | [`impala_list_databases`](#impala_list_databases), [`impala_list_tables`](#impala_list_tables), [`impala_describe_table`](#impala_describe_table), [`impala_execute_query`](#impala_execute_query), [`impala_explain_query`](#impala_explain_query), [`impala_get_table_details`](#impala_get_table_details) | `IMPALA_HOSTS` is set |
| [Ranger](#ranger) | [`ranger_list_services`](#ranger_list_services), [`ranger_search_policies`](#ranger_search_policies), [`ranger_get_policy`](#ranger_get_policy), [`ranger_get_user_roles`](#ranger_get_user_roles), [`ranger_search_access_audits`](#ranger_search_access_audits), [`ranger_search_changes`](#ranger_search_changes) | `RANGER_URL` is set |
| [Atlas](#atlas) | [`atlas_get_ontology`](#atlas_get_ontology), [`atlas_search_entities`](#atlas_search_entities), [`atlas_get_entity`](#atlas_get_entity), [`atlas_get_lineage`](#atlas_get_lineage), [`atlas_get_entity_audit`](#atlas_get_entity_audit), [`atlas_list_classifications`](#atlas_list_classifications), [`atlas_list_glossaries`](#atlas_list_glossaries), [`atlas_list_glossary_terms`](#atlas_list_glossary_terms), [`atlas_get_glossary_term`](#atlas_get_glossary_term) | `ATLAS_URL` is set |
| [Semantic Search](#semantic_search) | [`semantic_search_list_indices`](#semantic_search_list_indices), [`semantic_search_describe_index`](#semantic_search_describe_index), [`semantic_search_query_documents`](#semantic_search_query_documents), [`semantic_search_count_documents`](#semantic_search_count_documents) | `SEMANTIC_SEARCH_URL` / `SEMANTIC_SEARCH_TOKEN_URL` is set |

<a id="server"></a>

## Server

### whoami

*Who am I*

Report the authenticated user this session runs as and which services are available.

No arguments.

| Result field | Holds |
|---|---|
| `user` | the signed-in user every call of this session runs as |
| `profile` | what the directory says about the user: the attributes named in LDAP_PROFILE_ATTRIBUTES. Empty without them |
| `impersonation` | true when the cluster services are asked as this user, which is the normal setting |
| `backend_auth` | how the server itself signs in to the cluster: kerberos or basic |
| `services` | the services whose tools are on: impala, ranger, atlas, semantic_search |

**Example**

Arguments:

```json
{}
```

Result:

```json
{
  "user": "analyst",
  "profile": {},
  "impersonation": true,
  "backend_auth": "kerberos",
  "services": ["impala", "ranger", "atlas", "semantic_search"]
}
```

<a id="impala"></a>

## Impala

### impala_list_databases

*List Impala databases*

List the Impala databases visible to the calling user.

No arguments.

| Result field | Holds |
|---|---|
| `databases` | names of the databases the user may see |

**Example**

Arguments:

```json
{}
```

Result:

```json
{"databases": ["default", "sales"]}
```

### impala_list_tables

*List Impala tables*

List the tables in an Impala database that the calling user may see. Defaults to the configured database.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `database` | string | `""` | the database to list; the configured one when empty |

| Result field | Holds |
|---|---|
| `database` | the database that was listed |
| `tables` | names of its tables and views that the user may see |

**Example**

Arguments:

```json
{"database": "sales"}
```

Result:

```json
{"database": "sales", "tables": ["customers", "orders"]}
```

### impala_describe_table

*Describe an Impala table*

Return column names, types and comments of an Impala table.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `table` | string | required | the table's name |
| `database` | string | `""` | its database; the configured one when empty |

| Result field | Holds |
|---|---|
| `database` | the database of the table |
| `table` | the table |
| `columns` | one object per column: name, type, comment |

**Example**

Arguments:

```json
{"table": "orders"}
```

Result:

```json
{
  "database": "sales",
  "table": "orders",
  "columns": [
    {"name": "order_no", "type": "string", "comment": "order number"},
    {"name": "customer_no", "type": "string", "comment": "who placed the order"},
    {"name": "region", "type": "string", "comment": "sales region"},
    {"name": "amount", "type": "decimal(18,2)", "comment": "order amount"},
    {"name": "order_dt", "type": "date", "comment": "order date"}
  ]
}
```

### impala_execute_query

*Run a read-only Impala query*

Run one read-only SQL statement (SELECT, WITH, SHOW, DESCRIBE, EXPLAIN) on Impala as the calling user.

Ranger row filters and column masks for that user apply. Returns columns, rows, row_count and `truncated` (true when more rows existed than `limit`). `limit` defaults to the server setting.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `query` | string | required | one SQL statement that reads: SELECT, WITH, SHOW, DESCRIBE or EXPLAIN |
| `limit` | integer | `0` | the most rows to return; 0 for the server's default. The server caps it |

| Result field | Holds |
|---|---|
| `columns` | column names, in order |
| `rows` | the rows, each a list of values in the order of `columns` |
| `row_count` | how many rows are in `rows` |
| `truncated` | true when there were more rows than were returned |
| `duration_ms` | how long Impala took, in milliseconds |
| `size_limited` | only when values or rows were cut to fit the size limits: values_cut and value_limit_chars, rows_dropped and result_limit_chars |
| `notices` | only when a result policy acted: a list of {code, text}. The codes are listed under Notices and refusals |
| `notice` | the texts of `notices` as one string |
| `suppressed_rows` | only when a result policy left rows out: how many |
| `policy` | only when a result policy acted: what each policy did, in its own fields, and `executed_statement` when the statement that ran is not the one that was asked for |

**Example**

Arguments:

```json
{
  "query": "SELECT region, count(*) AS orders, sum(amount) AS amount FROM sales.orders WHERE order_dt >= '2026-01-01' GROUP BY region ORDER BY amount DESC",
  "limit": 10
}
```

Result:

```json
{
  "columns": ["region", "orders", "amount"],
  "rows": [["east", 5210, "1843200.50"], ["west", 4875, "1620045.00"], ["north", 4306, "1198730.25"]],
  "row_count": 3,
  "truncated": false,
  "duration_ms": 412
}
```

### impala_explain_query

*Explain an Impala query*

Return Impala's plan for a SELECT statement without running it.

Use it to check a statement before running it (a wrong column or table name fails here, and costs nothing), and to see why a query is slow: which tables are scanned, how they are joined, and the memory estimate.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `query` | string | required | a SELECT statement, or WITH ... SELECT |

| Result field | Holds |
|---|---|
| `plan` | Impala's plan as text, one line per step |

**Example**

Arguments:

```json
{"query": "SELECT region, sum(amount) FROM sales.orders GROUP BY region"}
```

Result:

```json
{"plan": "(text, shown below)"}
```

`plan`, the text:

```text
Max Per-Host Resource Reservation: Memory=3.94MB Threads=4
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
   row-size=28B cardinality=14.39K
```

### impala_get_table_details

*Get details of an Impala table*

Describe an Impala table beyond its columns: partition columns, table type and file format, whether it is an Iceberg table, row count and size as of the last statistics, when it was created, and its properties.

Optional parts, each one more statement:

```text
column_stats  distinct values, nulls and sizes per column (from COMPUTE STATS; -1 means not computed)
partitions    the partitions with their rows and files (up to 500)
history       the snapshots of an Iceberg table: when the data was last changed
```

| Argument | Type | Default | What it is |
|---|---|---|---|
| `table` | string | required | the table's name |
| `database` | string | `""` | its database; the configured one when empty |
| `column_stats` | boolean | `false` | also return distinct values, nulls and sizes per column (from COMPUTE STATS; -1 means not computed) |
| `partitions` | boolean | `false` | also return the partitions with their rows and files (up to 500) |
| `history` | boolean | `false` | also return the snapshots of an Iceberg table: when the data was last changed |

| Result field | Holds |
|---|---|
| `database` | the database of the table |
| `table` | the table |
| `columns` | one object per column: name, type, comment |
| `partition_columns` | the columns the table is partitioned by, in the same form |
| `type` | the table type as Impala reports it, for example MANAGED_TABLE or EXTERNAL_TABLE |
| `iceberg` | true for an Iceberg table |
| `file_format` | the file format, for example parquet |
| `comment` | the table's comment |
| `owner` | the owner |
| `created` | when the table was created, as Impala writes it |
| `location` | where the files are |
| `rows` | row count as of the last COMPUTE STATS; -1 or null when statistics were never computed |
| `files` | number of files, as of the last statistics |
| `size_bytes` | total size in bytes, as of the last statistics |
| `stats_computed_at` | when statistics were last computed (UTC) |
| `current_snapshot_at` | Iceberg: when the current snapshot was written (UTC) |
| `properties` | the table properties, without the very long ones |
| `column_stats` | only with column_stats: one object per column, under Impala's own column names |
| `partitions` | only with partitions: one object per partition, up to 500, under Impala's own column names |
| `partitions_truncated` | only with partitions: true when there are more than 500 |
| `history` | only with history: the snapshots of an Iceberg table; null for any other table |

**Example**

Arguments:

```json
{"table": "orders"}
```

Result:

```json
{
  "database": "sales",
  "table": "orders",
  "columns": [
    {"name": "order_no", "type": "string", "comment": "order number"},
    {"name": "customer_no", "type": "string", "comment": "who placed the order"},
    {"name": "region", "type": "string", "comment": "sales region"},
    {"name": "amount", "type": "decimal(18,2)", "comment": "order amount"}
  ],
  "partition_columns": [{"name": "order_dt", "type": "date", "comment": "order date"}],
  "type": "EXTERNAL_TABLE",
  "iceberg": true,
  "file_format": "parquet",
  "comment": "one row per order",
  "owner": "etl",
  "created": "Wed Dec 09 13:10:52 UTC 2026",
  "location": "hdfs://ns1/warehouse/tablespace/external/hive/sales.db/orders",
  "rows": 14391,
  "files": 12,
  "size_bytes": 331099,
  "stats_computed_at": "2026-12-09T04:11:16Z",
  "current_snapshot_at": "2026-12-09T04:11:15Z",
  "properties": {
    "comment": "one row per order",
    "current-snapshot-timestamp-ms": "1796789475627",
    "impala.lastComputeStatsTime": "1796789476",
    "numFiles": "12",
    "numRows": "14391",
    "table_type": "ICEBERG",
    "totalSize": "331099",
    "write.format.default": "parquet"
  }
}
```

<a id="ranger"></a>

## Ranger

### ranger_list_services

*List Ranger services*

List Ranger policy services (for example cm_hive, cm_atlas) visible to the calling user.

No arguments.

| Result field | Holds |
|---|---|
| `services` | one object per service: id, name, type, enabled |

**Example**

Arguments:

```json
{}
```

Result:

```json
{
  "services": [
    {"id": 3, "name": "cm_hive", "type": "hive", "enabled": true},
    {"id": 5, "name": "cm_atlas", "type": "atlas", "enabled": true}
  ]
}
```

### ranger_search_policies

*Search Ranger policies*

Search Ranger policies, in one service or in all of them. Filters are optional and combined with AND.

policy_type is "access", "masking" or "row_filter". `user` and `group` find the policies that name them directly. `tag` finds the tag-based policies for an Atlas classification. Returns a summary per policy with the users, groups and roles it names; use ranger_get_policy for the full definition. `total` counts every match; page through them with `offset`.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `service_name` | string | `""` | search this Ranger service only, for example cm_hive; all of them when empty |
| `name_contains` | string | `""` | part of the policy's name |
| `database` | string | `""` | policies on this database |
| `table` | string | `""` | policies on this table |
| `user` | string | `""` | policies that name this user directly |
| `group` | string | `""` | policies that name this group directly |
| `policy_type` | string | `""` | "access", "masking" or "row_filter" |
| `tag` | string | `""` | the tag-based policies for this Atlas classification |
| `limit` | integer | `50` | the most policies to return (1 to 500) |
| `offset` | integer | `0` | where to start, for the next page |

| Result field | Holds |
|---|---|
| `service` | the service that was searched; null for all of them |
| `total` | how many policies match, over all pages |
| `offset` | where this page starts |
| `policies` | one summary per policy: id, name, service, type (access, masking, row_filter), enabled, description, resources, items (how many policy items), users, groups, roles (up to 50 names each) |

**Example**

Arguments:

```json
{"database": "sales", "policy_type": "row_filter"}
```

Result:

```json
{
  "service": null,
  "total": 1,
  "offset": 0,
  "policies": [
    {
      "id": 413,
      "name": "orders by region",
      "service": "cm_hive",
      "type": "row_filter",
      "enabled": true,
      "description": "each sales team sees the orders of its region",
      "resources": {"database": ["sales"], "table": ["orders"]},
      "items": 2,
      "users": ["analyst"],
      "groups": ["sales_east"],
      "roles": ["sales_hq"]
    }
  ]
}
```

### ranger_get_policy

*Get a Ranger policy*

Return the full definition of a Ranger policy by its numeric id.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `policy_id` | integer | required | the policy's number: `id` in the results of ranger_search_policies |

**Result**: Ranger's own record of the policy, as Ranger gives it: id, name, service, policyType, isEnabled, resources, policyItems, denyPolicyItems, rowFilterPolicyItems, dataMaskPolicyItems and the rest

**Example**

Arguments:

```json
{"policy_id": 413}
```

Result:

```json
{
  "id": 413,
  "guid": "0d6c3a52-7e1b-4f0a-9c38-5b2e8a1d4f67",
  "isEnabled": true,
  "version": 3,
  "service": "cm_hive",
  "serviceType": "hive",
  "name": "orders by region",
  "policyType": 2,
  "policyPriority": 0,
  "description": "each sales team sees the orders of its region",
  "isAuditEnabled": true,
  "resources": {
    "database": {"values": ["sales"], "isExcludes": false, "isRecursive": false},
    "table": {"values": ["orders"], "isExcludes": false, "isRecursive": false}
  },
  "policyItems": [],
  "denyPolicyItems": [],
  "allowExceptions": [],
  "denyExceptions": [],
  "dataMaskPolicyItems": [],
  "rowFilterPolicyItems": [
    {
      "accesses": [{"type": "select", "isAllowed": true}],
      "users": ["analyst"],
      "groups": ["sales_east"],
      "roles": [],
      "conditions": [],
      "delegateAdmin": false,
      "rowFilterInfo": {"filterExpr": "region = 'east'"}
    },
    {
      "accesses": [{"type": "select", "isAllowed": true}],
      "users": [],
      "groups": [],
      "roles": ["sales_hq"],
      "conditions": [],
      "delegateAdmin": false,
      "rowFilterInfo": {"filterExpr": "1=1"}
    }
  ],
  "options": {},
  "validitySchedules": [],
  "policyLabels": [],
  "zoneName": "",
  "isDenyAllElse": false
}
```

The record is a shortened sample of what the service gives. A real one has more fields.

### ranger_get_user_roles

*Get the Ranger roles of a user*

List the Ranger roles a user holds. Policies may grant access to a role instead of to users and groups.

Defaults to the calling user. Looking up somebody else takes administrator rights in Ranger.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `user` | string | `""` | whose roles; the calling user when empty. Looking up somebody else takes administrator rights in Ranger |

| Result field | Holds |
|---|---|
| `user` | the user the roles belong to |
| `roles` | names of the Ranger roles the user holds, sorted |

**Example**

Arguments:

```json
{}
```

Result:

```json
{"user": "analyst", "roles": ["audit_readers", "sales_readers"]}
```

### ranger_search_access_audits

*Search Ranger access audits*

Search Ranger data-access audit records (who accessed what, allowed or denied), newest first.

`user` is whose access to look for. access_result is "allowed" or "denied". Dates are YYYY-MM-DD. `resource` is a database or database.table. access_type is what was done (for example select). exclude_service_users leaves out the accounts of the cluster's own services. `total` counts every match: with limit 1 this answers "how many". Needs audit read permission in Ranger.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `user` | string | `""` | whose access to look for |
| `service_name` | string | `""` | the Ranger service, for example cm_hive |
| `access_result` | string | `""` | "allowed" or "denied" |
| `start_date` | string | `""` | from this day on, written YYYY-MM-DD |
| `end_date` | string | `""` | up to this day, written YYYY-MM-DD |
| `resource` | string | `""` | a database, or database.table |
| `access_type` | string | `""` | what was done, for example select |
| `exclude_service_users` | boolean | `false` | leave out the accounts of the cluster's own services |
| `limit` | integer | `50` | the most records to return (1 to 500) |
| `offset` | integer | `0` | where to start, for the next page |

| Result field | Holds |
|---|---|
| `total` | how many records match, over all pages |
| `audits` | one object per record, newest first, under Ranger's own field names: eventTime, requestUser, repoName, resourcePath, resourceType, accessType, accessResult (1 allowed, 0 denied), policyId, clientIP, aclEnforcer, requestData |

**Example**

Arguments:

```json
{"access_result": "denied", "start_date": "2026-12-01", "limit": 2}
```

Result:

```json
{
  "total": 31,
  "audits": [
    {
      "eventTime": "2026-12-23T06:32:46Z",
      "requestUser": "intern",
      "repoName": "cm_hive",
      "resourcePath": "sales/customers/phone",
      "resourceType": "@column",
      "accessType": "select",
      "accessResult": 0,
      "policyId": -1,
      "clientIP": "10.0.0.9",
      "aclEnforcer": "ranger-acl",
      "requestData": "select phone from sales.customers limit 10"
    },
    {
      "eventTime": "2026-12-22T01:15:03Z",
      "requestUser": "intern",
      "repoName": "cm_hive",
      "resourcePath": "sales/orders",
      "resourceType": "@table",
      "accessType": "update",
      "accessResult": 0,
      "policyId": -1,
      "clientIP": "10.0.0.9",
      "aclEnforcer": "ranger-acl",
      "requestData": "update sales.orders set amount = 0"
    }
  ]
}
```

### ranger_search_changes

*Search changes made in Ranger*

Search the record of changes made in Ranger (who created, updated or deleted what, and when), newest first.

object_type is "policy", "service", "user", "group", or empty for everything. action is "create", "update" or "delete". Dates are YYYY-MM-DD. Each record has a transaction_id: give it back in `transaction_id` to see what the change was, field by field (previous and new value). Needs administrator or auditor rights.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `object_type` | string | `"policy"` | "policy", "service", "user" or "group"; empty for everything |
| `action` | string | `""` | "create", "update" or "delete" |
| `changed_by` | string | `""` | who made the change |
| `start_date` | string | `""` | from this day on, written YYYY-MM-DD |
| `end_date` | string | `""` | up to this day, written YYYY-MM-DD |
| `transaction_id` | string | `""` | the transaction_id of one change record: returns that change field by field |
| `limit` | integer | `50` | the most records to return (1 to 500) |
| `offset` | integer | `0` | where to start, for the next page |

| Result field | Holds |
|---|---|
| `total` | how many change records match, over all pages. Not with transaction_id |
| `offset` | where this page starts. Not with transaction_id |
| `changes` | without transaction_id, one object per change, newest first: time, changed_by, action, object_type, object_id, object_name, transaction_id. With transaction_id, one object per changed field, under Ranger's own names: createDate, owner, objectName, action, attributeName, previousValue, newValue |
| `transaction_id` | only with transaction_id: the one that was asked for |

**Example**

Arguments:

```json
{"object_type": "policy", "limit": 2}
```

Result:

```json
{
  "total": 355,
  "offset": 0,
  "changes": [
    {
      "time": "2026-12-16T02:40:02Z",
      "changed_by": "admin",
      "action": "update",
      "object_type": "policy",
      "object_id": 413,
      "object_name": "orders by region",
      "transaction_id": "50593958841369453"
    },
    {
      "time": "2026-12-09T07:12:44Z",
      "changed_by": "admin",
      "action": "create",
      "object_type": "policy",
      "object_id": 413,
      "object_name": "orders by region",
      "transaction_id": "50593958841361020"
    }
  ]
}
```

<a id="atlas"></a>

## Atlas

### atlas_get_ontology

*Get the business ontology*

Return the business ontology of a database from Atlas as one document: every table and column with its description, classifications and linked glossary terms, and the business glossary (concepts, metrics with formulas and filters, rules, period expressions, synonyms).

Call this FIRST, before writing SQL for any business question, and build the SQL from these definitions rather than from column names alone. Defaults to the configured database. The document is kept for a short time; `refresh` reads Atlas again now (use it right after the glossary or the tables changed).

| Argument | Type | Default | What it is |
|---|---|---|---|
| `database` | string | `""` | the database to describe; the configured one when empty |
| `include_provenance` | boolean | `false` | keep the lines of a term's definition that say where it comes from (source, evidence) |
| `refresh` | boolean | `false` | read Atlas again now instead of using the kept document |

| Result field | Holds |
|---|---|
| `database` | the database the document describes |
| `glossaries` | names of the glossaries that were used |
| `tables` | how many tables the document describes |
| `columns` | how many columns |
| `terms` | how many glossary terms |
| `codes` | how many code values (from ONTOLOGY_CODE_TABLE) |
| `restricted_tables` | how many tables carry a classification the site marks as restricted |
| `ontology` | the document itself, as text |

**Example**

Arguments:

```json
{}
```

Result:

```json
{
  "database": "sales",
  "glossaries": ["Business"],
  "tables": 2,
  "columns": 9,
  "terms": 2,
  "codes": 0,
  "restricted_tables": 0,
  "ontology": "(text, shown below)"
}
```

`ontology`, the text:

```text
## 테이블과 컬럼: sales (2개 테이블)

### sales.customers [분류: PII]
one row per customer
- `customer_no` string: customer number
- `name` string: customer name (분류: PII)
- `phone` string: phone number (분류: PII)
- `joined_dt` date: day the customer joined

### sales.orders [분류: FINANCE]
one row per order
- `order_no` string: order number
- `customer_no` string: who placed the order
- `region` string: sales region
- `amount` decimal(18,2): order amount (용어: net sales)
- `order_dt` date: order date

## 용어집: Business
the words the sales teams use

### metrics (1)
- **net sales**: sales after returns
  - formula: sum(amount) - sum(returned_amount)
  - filter: orders that were not cancelled
  - 동의어(용어): revenue

### 기타 (1)
- **active customer**: a customer with an order in the last 12 months
  - rule: at least one order with order_dt in the last 12 months
```

### atlas_search_entities

*Search the Atlas catalog*

Search the Atlas catalog. Give a free-text query, an entity type, a classification (tag), or a combination.

Tables are hive_table or iceberg_table (an Iceberg table is not a hive_table), columns hive_column or iceberg_column. To work with one table whose name is known, atlas_get_entity, atlas_get_lineage and atlas_get_entity_audit take `table` directly.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `query` | string | `""` | free text to look for |
| `type_name` | string | `""` | an entity type, for example iceberg_table |
| `classification` | string | `""` | a classification (tag) the entities carry |
| `limit` | integer | `25` | the most entities to return (1 to 200) |
| `offset` | integer | `0` | where to start, for the next page |

| Result field | Holds |
|---|---|
| `approximate_count` | about how many entities match, as Atlas estimates it |
| `entities` | one summary per entity: guid, type, name, qualified_name, status, classifications, terms |

**Example**

Arguments:

```json
{"classification": "PII"}
```

Result:

```json
{
  "approximate_count": 1,
  "entities": [
    {
      "guid": "7b1f0d3a-9c44-4d0e-8a61-2f5e7c9b1a20",
      "type": "iceberg_table",
      "name": "customers",
      "qualified_name": "sales.customers@cm",
      "status": "ACTIVE",
      "classifications": ["PII"],
      "terms": ["active customer"]
    }
  ]
}
```

### atlas_get_entity

*Get an Atlas entity*

Return an Atlas entity with its attributes, classifications and glossary terms.

Look it up by guid; by `table` (and `database`, which defaults to the configured one); or by type_name plus qualified_name (for example hive_table and db.table@cluster).

| Argument | Type | Default | What it is |
|---|---|---|---|
| `guid` | string | `""` | the entity's guid |
| `type_name` | string | `""` | the entity's type, for example hive_table; goes with qualified_name |
| `qualified_name` | string | `""` | the entity's qualified name, for example db.table@cluster; goes with type_name |
| `table` | string | `""` | a table's name, in place of a guid |
| `database` | string | `""` | the table's database; the configured one when empty |

**Result**: Atlas's own record of the entity, as Atlas gives it: guid, typeName, status, attributes, classifications, meanings (glossary terms), relationshipAttributes and the rest

**Example**

Arguments:

```json
{"table": "customers"}
```

Result:

```json
{
  "typeName": "iceberg_table",
  "guid": "7b1f0d3a-9c44-4d0e-8a61-2f5e7c9b1a20",
  "status": "ACTIVE",
  "createdBy": "etl",
  "updatedBy": "steward",
  "createTime": 1796789452000,
  "updateTime": 1797063215683,
  "version": 0,
  "attributes": {
    "name": "customers",
    "qualifiedName": "sales.customers@cm",
    "comment": "one row per customer",
    "description": null,
    "owner": "etl",
    "columns": [
      {"guid": "a2000000-0000-4000-8000-000000000000", "typeName": "iceberg_column"},
      {"guid": "a2000000-0000-4000-8000-000000000001", "typeName": "iceberg_column"},
      {"guid": "a2000000-0000-4000-8000-000000000002", "typeName": "iceberg_column"},
      {"guid": "a2000000-0000-4000-8000-000000000003", "typeName": "iceberg_column"}
    ]
  },
  "classifications": [
    {
      "typeName": "PII",
      "entityGuid": "7b1f0d3a-9c44-4d0e-8a61-2f5e7c9b1a20",
      "entityStatus": "ACTIVE",
      "propagate": true
    }
  ],
  "meanings": [
    {
      "termGuid": "3a7c5e9b-2d4f-4b6a-8c1e-0f9d8e7c6b5a",
      "displayText": "active customer",
      "relationGuid": "3a7c5e9b-rel"
    }
  ],
  "relationshipAttributes": {
    "columns": [
      {
        "guid": "a2000000-0000-4000-8000-000000000000",
        "typeName": "iceberg_column",
        "displayText": "customer_no"
      },
      {"guid": "a2000000-0000-4000-8000-000000000001", "typeName": "iceberg_column", "displayText": "name"},
      {"guid": "a2000000-0000-4000-8000-000000000002", "typeName": "iceberg_column", "displayText": "phone"},
      {
        "guid": "a2000000-0000-4000-8000-000000000003",
        "typeName": "iceberg_column",
        "displayText": "joined_dt"
      }
    ]
  },
  "labels": []
}
```

The record is a shortened sample of what the service gives. A real one has more fields.

### atlas_get_lineage

*Get the lineage of an Atlas entity*

Return the lineage graph of an Atlas entity: where its data comes from (INPUT), where it goes (OUTPUT), or BOTH. Name the entity by guid, or a table by `table` (and `database`).

| Argument | Type | Default | What it is |
|---|---|---|---|
| `guid` | string | `""` | the entity's guid |
| `direction` | string | `"BOTH"` | INPUT (where the data comes from), OUTPUT (where it goes) or BOTH |
| `depth` | integer | `3` | how many steps to follow (1 to 10) |
| `table` | string | `""` | a table's name, in place of a guid |
| `database` | string | `""` | the table's database; the configured one when empty |

| Result field | Holds |
|---|---|
| `base_guid` | the entity the graph was drawn from |
| `entities` | the entities in the graph by guid, each a summary: guid, type, name, qualified_name, status, classifications, terms |
| `relations` | the edges of the graph: {from, to}, both guids |

**Example**

Arguments:

```json
{"table": "orders", "direction": "INPUT", "depth": 1}
```

Result:

```json
{
  "base_guid": "c6dee52e-55c2-4626-b99c-25491ccd7f93",
  "entities": {
    "c6dee52e-55c2-4626-b99c-25491ccd7f93": {
      "guid": "c6dee52e-55c2-4626-b99c-25491ccd7f93",
      "type": "iceberg_table",
      "name": "orders",
      "qualified_name": "sales.orders@cm",
      "status": "ACTIVE",
      "classifications": ["FINANCE"],
      "terms": ["net sales"]
    },
    "5d2c8e1f-7a3b-4c9d-b0e6-4f1a2b3c4d5e": {
      "guid": "5d2c8e1f-7a3b-4c9d-b0e6-4f1a2b3c4d5e",
      "type": "hive_process",
      "name": "load sales.orders",
      "qualified_name": "sales.orders@cm:1796789452000",
      "status": "ACTIVE",
      "classifications": [],
      "terms": []
    },
    "0e9a4c7d-13f2-4b8e-a5d6-91c3b7e2f804": {
      "guid": "0e9a4c7d-13f2-4b8e-a5d6-91c3b7e2f804",
      "type": "hive_table",
      "name": "orders_raw",
      "qualified_name": "staging.orders_raw@cm",
      "status": "ACTIVE",
      "classifications": [],
      "terms": []
    }
  },
  "relations": [
    {"from": "0e9a4c7d-13f2-4b8e-a5d6-91c3b7e2f804", "to": "5d2c8e1f-7a3b-4c9d-b0e6-4f1a2b3c4d5e"},
    {"from": "5d2c8e1f-7a3b-4c9d-b0e6-4f1a2b3c4d5e", "to": "c6dee52e-55c2-4626-b99c-25491ccd7f93"}
  ]
}
```

### atlas_get_entity_audit

*Get the change history of an Atlas entity*

Return what was changed on an Atlas entity, by whom and when, newest first: classifications (tags) added or removed, attributes and business metadata updated, glossary terms assigned.

Name the entity by guid, or a table by `table` (and `database`).

| Argument | Type | Default | What it is |
|---|---|---|---|
| `guid` | string | `""` | the entity's guid |
| `table` | string | `""` | a table's name, in place of a guid |
| `database` | string | `""` | the table's database; the configured one when empty |
| `limit` | integer | `25` | the most changes to return (1 to 200) |

| Result field | Holds |
|---|---|
| `guid` | the entity |
| `events` | one object per change, newest first: time (UTC), user, action, details (the first 500 characters) |

**Example**

Arguments:

```json
{"table": "customers", "limit": 2}
```

Result:

```json
{
  "guid": "7b1f0d3a-9c44-4d0e-8a61-2f5e7c9b1a20",
  "events": [
    {
      "time": "2026-12-12T08:13:35Z",
      "user": "steward",
      "action": "CLASSIFICATION_ADD",
      "details": "Added classification: {\"typeName\":\"PII\",\"propagate\":true}"
    },
    {
      "time": "2026-12-09T04:10:52Z",
      "user": "etl",
      "action": "ENTITY_CREATE",
      "details": "Created: {\"typeName\":\"iceberg_table\",\"attributes\":{\"qualifiedName\":\"sales.customers@cm\",\"name\":\"customers\"}}"
    }
  ]
}
```

### atlas_list_classifications

*List Atlas classifications*

List the classification (tag) types defined in Atlas.

No arguments.

| Result field | Holds |
|---|---|
| `classifications` | names of the classification types, sorted |

**Example**

Arguments:

```json
{}
```

Result:

```json
{"classifications": ["FINANCE", "PII"]}
```

### atlas_list_glossaries

*List Atlas glossaries*

List Atlas business glossaries with their term counts.

No arguments.

| Result field | Holds |
|---|---|
| `glossaries` | one object per glossary: guid, name, description, terms (how many) |

**Example**

Arguments:

```json
{}
```

Result:

```json
{
  "glossaries": [
    {
      "guid": "2f9b6f0e-4f1d-4a7b-9d3e-6c5a1b2e8f10",
      "name": "Business",
      "description": "the words the sales teams use",
      "terms": 2
    }
  ]
}
```

### atlas_list_glossary_terms

*List the terms of an Atlas glossary*

List the terms of an Atlas glossary.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `glossary_guid` | string | required | the glossary's guid, from atlas_list_glossaries |
| `limit` | integer | `100` | the most terms to return (1 to 500) |
| `offset` | integer | `0` | where to start, for the next page |

| Result field | Holds |
|---|---|
| `terms` | one object per term: guid, name, description, assigned_entities (how many) |

**Example**

Arguments:

```json
{"glossary_guid": "2f9b6f0e-4f1d-4a7b-9d3e-6c5a1b2e8f10"}
```

Result:

```json
{
  "terms": [
    {
      "guid": "941458b3-d1e2-40ad-af45-bd58ae980564",
      "name": "net sales",
      "description": "sales after returns",
      "assigned_entities": 2
    },
    {
      "guid": "3a7c5e9b-2d4f-4b6a-8c1e-0f9d8e7c6b5a",
      "name": "active customer",
      "description": "a customer with an order in the last 12 months",
      "assigned_entities": 1
    }
  ]
}
```

### atlas_get_glossary_term

*Get an Atlas glossary term*

Return one glossary term in full: its definition, the categories it is in, the terms related to it, and the tables and columns it is assigned to (up to 100).

| Argument | Type | Default | What it is |
|---|---|---|---|
| `term_guid` | string | required | the term's guid, from atlas_list_glossary_terms |

| Result field | Holds |
|---|---|
| `guid` | the term |
| `name` | its name |
| `qualified_name` | its name with the glossary, name@glossary |
| `description` | the short description |
| `definition` | the long description: the full definition |
| `categories` | names of the categories the term is in |
| `classifications` | names of the classifications on the term |
| `related` | names of related terms by kind (synonyms, antonyms, seeAlso, preferredTerms, replacedBy, classifies, isA); only the kinds that have any |
| `assigned_entities` | up to 100 of the tables and columns the term is assigned to: guid, type, name |
| `assigned_total` | how many it is assigned to in all |

**Example**

Arguments:

```json
{"term_guid": "941458b3-d1e2-40ad-af45-bd58ae980564"}
```

Result:

```json
{
  "guid": "941458b3-d1e2-40ad-af45-bd58ae980564",
  "name": "net sales",
  "qualified_name": "net sales@Business",
  "description": "sales after returns",
  "definition": "(text, shown below)",
  "categories": ["metrics"],
  "classifications": [],
  "related": {"synonyms": ["revenue"]},
  "assigned_entities": [
    {"guid": "c6dee52e-55c2-4626-b99c-25491ccd7f93", "type": "iceberg_table", "name": "orders"},
    {"guid": "a1000000-0000-4000-8000-000000000003", "type": "iceberg_column", "name": "amount"}
  ],
  "assigned_total": 2
}
```

`definition`, the text:

```text
formula: sum(amount) - sum(returned_amount)
filter: orders that were not cancelled
```

<a id="semantic_search"></a>

## Semantic Search

### semantic_search_list_indices

*List Semantic Search indices*

List the Semantic Search (OpenSearch) indices whose name matches a pattern, with their document counts.

`pattern` is a name with \* (for example "docs-\*"). Being listed does not mean the calling user may read an index: Ranger decides that when they search. `documents` is the size of the index, not how many of them the user may read; semantic_search_count_documents gives that. `hidden` counts the indices this site keeps out of lists (its own logs, for example); they are not documents to search.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `pattern` | string | `"*"` | an index name, a pattern with \* (for example "docs-\*"), or several separated by commas |
| `limit` | integer | `100` | the most indices to return (1 to 500) |

| Result field | Holds |
|---|---|
| `indices` | one object per index: index (its name), documents (the size of the index, not how many of them the user may read; null when the user may not see index statistics) |
| `total` | how many indices match |
| `truncated` | true when there are more than were returned |
| `hidden` | only when the site keeps some out of lists (SEMANTIC_SEARCH_HIDDEN_INDICES): how many were left out |

**Example**

Arguments:

```json
{}
```

Result:

```json
{
  "indices": [{"index": "docs-handbook", "documents": 1250}, {"index": "docs-policies", "documents": 86}],
  "total": 2,
  "truncated": false,
  "hidden": 1
}
```

### semantic_search_describe_index

*Describe a Semantic Search index*

Describe the fields of a Semantic Search index: name and type, and for a vector field its dimension.

Read this before writing a query: a keyword query goes to a text field, a semantic (neural) query to a vector field.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `index` | string | required | an index name, a pattern with \*, or several separated by commas |

| Result field | Holds |
|---|---|
| `indices` | up to 20 indices, each with index (its name) and fields: name and type per field, and for a vector field vector (true), dimension and model_id where the index sets them |
| `total` | how many indices match |
| `truncated` | true when more than 20 match |

**Example**

Arguments:

```json
{"index": "docs-handbook"}
```

Result:

```json
{
  "indices": [
    {
      "index": "docs-handbook",
      "fields": [
        {"name": "content", "type": "text"},
        {"name": "embedding", "type": "knn_vector", "vector": true, "dimension": 768},
        {"name": "owner.team", "type": "keyword"},
        {"name": "title", "type": "text"},
        {"name": "updated", "type": "date"}
      ]
    }
  ],
  "total": 1,
  "truncated": false
}
```

### semantic_search_query_documents

*Search documents in Semantic Search*

Search the documents of a Semantic Search index with an OpenSearch query, as the calling user.

Ranger decides which indices and which documents the user may read. `query` is what goes under "query" in a search body:

```text
{"match": {"content": "annual leave"}}                                   keyword search
{"neural": {"embedding": {"query_text": "annual leave", "k": 10}}}       semantic search on a vector field
{"hybrid": {"queries": [{"match": {...}}, {"neural": {...}}]}}           both together
```

A neural query also needs "model_id" unless the index sets a default model. A hybrid query needs a search pipeline set as the default of the index. `limit` is how many documents come back, `fields` what comes back of each. Embeddings are left out of the result.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `index` | string | required | the index to search: a name, a pattern with \*, or several separated by commas |
| `query` | object | required | what goes under "query" in an OpenSearch search body |
| `limit` | integer | `10` | how many documents come back; the server caps it |
| `fields` | list of strings | `null` | which fields of each document come back; all of them when left out |

| Result field | Holds |
|---|---|
| `total` | how many documents match, as far as OpenSearch counted |
| `total_is_lower_bound` | true when OpenSearch stopped counting: there are at least `total` |
| `duration_ms` | how long the search took, in milliseconds |
| `timed_out` | true when the search ran out of time and returned what it had |
| `hits` | the documents, best match first: index, id, score, source (the document's fields, without embeddings) |

**Example**

Arguments:

```json
{"index": "docs-handbook", "query": {"match": {"content": "annual leave"}}, "limit": 2}
```

Result:

```json
{
  "total": 37,
  "total_is_lower_bound": false,
  "duration_ms": 12,
  "timed_out": false,
  "hits": [
    {
      "index": "docs-handbook",
      "id": "hb-0042",
      "score": 4.21,
      "source": {
        "title": "Annual leave",
        "content": "Employees take 15 days of annual leave a year. Leave is requested a week ahead.",
        "updated": "2026-03-02",
        "owner": {"team": "people"},
        "embedding": "<vector of 768 numbers left out>"
      }
    },
    {
      "index": "docs-handbook",
      "id": "hb-0107",
      "score": 2.87,
      "source": {
        "title": "Parental leave",
        "content": "Parental leave is taken in one block or in two.",
        "updated": "2026-06-18",
        "owner": {"team": "people"},
        "embedding": "<vector of 768 numbers left out>"
      }
    }
  ]
}
```

### semantic_search_count_documents

*Count documents in Semantic Search*

Count the documents of a Semantic Search index that match an OpenSearch query; all of them without one.

| Argument | Type | Default | What it is |
|---|---|---|---|
| `index` | string | required | the index to count in: a name, a pattern with \*, or several separated by commas |
| `query` | object | `null` | an OpenSearch query, as in semantic_search_query_documents; every document when left out |

| Result field | Holds |
|---|---|
| `index` | the index, as it was asked for |
| `count` | how many documents match, of those the user may read |

**Example**

Arguments:

```json
{"index": "docs-handbook", "query": {"match": {"content": "annual leave"}}}
```

Result:

```json
{"index": "docs-handbook", "count": 37}
```

<a id="codes"></a>

## Notices and refusals

- A refusal fails the call: the error ends with `refused[code]: text`, after the words the MCP library puts in front (`Error executing tool <tool name>: `).
- A notice comes inside a result that was changed: `notices` holds `{code, text}` for each, and `notice` the texts as one string.
- A client goes by the code. The sentence is for the person who asked, and may be shown as it is.
- The `small_count` codes belong to the built-in result policy of that name and appear only where a site switches it on. A site's own policies bring their own codes.

| Code | Kind | Meaning | Sentence |
|---|---|---|---|
| `query.single_statement` | refusal | More than one statement was sent. One statement at a time. | 한 번에 조회문 하나만 실행할 수 있습니다. |
| `query.read_only` | refusal | The statement would write, change or delete. Only statements that read are run. | 자료를 입력·수정·삭제하거나 구조를 바꾸는 요청은 실행하지 않습니다. 조회만 할 수 있습니다. |
| `query.unreadable` | refusal | The statement cannot be read: a quote or a comment is not closed. | 조회문을 읽을 수 없습니다. 따옴표나 주석이 닫혔는지 확인해 주세요. |
| `query.timeout` | refusal | The query ran longer than `IMPALA_TIMEOUT_SECONDS` and Impala stopped it. | 조회 시간이 제한을 넘어 중단했습니다. 조건을 좁혀 다시 요청해 주세요. |
| `server.rate_limited` | refusal | The user made more calls in one minute than `RATE_LIMIT_PER_MINUTE`. Any tool can answer this. | 요청이 너무 많습니다. 잠시 후 다시 시도해 주세요. |
| `small_count.below_minimum` | notice | Fewer customers than the minimum meet the conditions. No rows are returned. | 고객 수가 {n}명 미만으로 좁혀지는 결과는 제공할 수 없습니다. |
| `small_count.suppressed` | notice | Rows about fewer customers than the minimum were left out. The other rows are returned. | 고객 수가 {n}명 미만으로 좁혀지는 결과는 제공할 수 없습니다. 해당하는 {rows}개 항목은 표시하지 않았습니다. |
| `small_count.detail` | notice | The rows are about single customers, and this account may only see aggregates. No rows are returned. | 이 계정은 고객 단위 상세를 조회할 수 없고, 고객 {n}명 이상이 포함된 집계 결과만 조회할 수 있습니다. |
| `small_count.unverifiable` | refusal | The statement has a form in which the number of customers behind a row cannot be checked. It was not run. | 이 계정은 집계 결과만 조회할 수 있으며, 결과마다 해당 고객 수를 확인할 수 있어야 합니다. 요청하신 형태는 고객 수를 확인할 수 없어 조회하지 않았습니다. 집계 기준을 단순하게 바꿔 다시 요청해 주세요. |
| `small_count.difference` | notice | Held against an earlier result of the same user, this one would give away a group below the minimum. No rows are returned. | 앞선 조회 결과와 비교하면 고객 {n}명 미만 집단의 값을 계산할 수 있게 되어 이 조회는 제공할 수 없습니다. |
| `small_count.whole` | notice | Some groups are below the minimum, and the statement also asks for a total or a share from which they could be worked out. No rows are returned. | 고객 {n}명 미만인 묶음이 있어 표시할 수 없는데, 이 조회에는 전체 합계나 비중처럼 그 값을 계산할 수 있게 하는 항목이 함께 있어 결과를 제공할 수 없습니다. 합계와 비중 없이 묶음별 값만 다시 요청해 주세요. |
| `small_count.identifier_columns` | notice | Columns that identify a customer were left out of the result. | 이 계정은 집계 결과만 조회할 수 있어, 고객 식별 정보가 담긴 항목({columns})은 표시하지 않았습니다. |
