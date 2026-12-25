<!-- Generated from the code by mcp/docgen/tools.py. Do not edit this page: change the tool (mcp/src/cloudera_mcp/tools/) or its Korean sentences (mcp/docgen/tools.ko.toml), then run the script. -->

# 도구 명세

[English](../en/tools.md) | 한국어

서버에는 도구가 26개 있습니다. 모두 읽기만 하고, 쓰는 도구는 없습니다.

- 모든 도구는 로그인한 사용자의 권한으로 실행됩니다. 결과는 클러스터가 그 사용자에게 보여 주는 만큼입니다. 허용과 거부는 이 서버가 아니라 Ranger가 정합니다.
- 설정하지 않은 서비스의 도구는 나오지 않습니다. 도구 하나하나는 `DISABLED_TOOLS`로 끕니다.
- 결과는 JSON 객체입니다. 아래 표에 항목이 있습니다.
- 오류는 문장으로 옵니다. 이 서버가 호출을 거절하면 `refused[코드]: 문장`으로 끝납니다([안내와 거절 코드](#codes) 참고). 클러스터 서비스가 거절하면 `HTTP 403: ...`처럼 그 서비스의 HTTP 상태로 시작합니다.
- 도구마다 접혀 있는 영문 설명은 AI 클라이언트가 도구를 고를 때 읽는 글 그대로입니다.
- 도구마다 예시가 있습니다: 호출 한 번의 인자와 돌아온 결과입니다. 가상의 클러스터(데이터베이스 `sales`)에 도구의 코드를 실제로 돌려서 만든 것이라, 항목과 그 안쪽 모양은 서버가 돌려주는 그대로입니다. 값은 지어낸 것입니다.

| 서비스 | 도구 | 나오는 조건 |
|---|---|---|
| [서버](#server) | [`whoami`](#whoami) | 항상 |
| [Impala](#impala) | [`impala_list_databases`](#impala_list_databases), [`impala_list_tables`](#impala_list_tables), [`impala_describe_table`](#impala_describe_table), [`impala_execute_query`](#impala_execute_query), [`impala_explain_query`](#impala_explain_query), [`impala_get_table_details`](#impala_get_table_details) | `IMPALA_HOSTS`을 설정했을 때 |
| [Ranger](#ranger) | [`ranger_list_services`](#ranger_list_services), [`ranger_search_policies`](#ranger_search_policies), [`ranger_get_policy`](#ranger_get_policy), [`ranger_get_user_roles`](#ranger_get_user_roles), [`ranger_search_access_audits`](#ranger_search_access_audits), [`ranger_search_changes`](#ranger_search_changes) | `RANGER_URL`을 설정했을 때 |
| [Atlas](#atlas) | [`atlas_get_ontology`](#atlas_get_ontology), [`atlas_search_entities`](#atlas_search_entities), [`atlas_get_entity`](#atlas_get_entity), [`atlas_get_lineage`](#atlas_get_lineage), [`atlas_get_entity_audit`](#atlas_get_entity_audit), [`atlas_list_classifications`](#atlas_list_classifications), [`atlas_list_glossaries`](#atlas_list_glossaries), [`atlas_list_glossary_terms`](#atlas_list_glossary_terms), [`atlas_get_glossary_term`](#atlas_get_glossary_term) | `ATLAS_URL`을 설정했을 때 |
| [Semantic Search](#semantic_search) | [`semantic_search_list_indices`](#semantic_search_list_indices), [`semantic_search_describe_index`](#semantic_search_describe_index), [`semantic_search_query_documents`](#semantic_search_query_documents), [`semantic_search_count_documents`](#semantic_search_count_documents) | `SEMANTIC_SEARCH_URL` / `SEMANTIC_SEARCH_TOKEN_URL`을 설정했을 때 |

<a id="server"></a>

## 서버

### whoami

지금 로그인한 사용자와 켜져 있는 서비스를 알려 줍니다. 연결을 확인할 때 먼저 불러 보기 좋습니다.

인자가 없습니다.

| 결과 항목 | 내용 |
|---|---|
| `user` | 이 세션의 모든 호출이 실행되는 사용자 |
| `profile` | 디렉터리에 있는 사용자 정보. `LDAP_PROFILE_ATTRIBUTES`에 적은 속성만 들어가고, 없으면 빈 객체 |
| `impersonation` | 클러스터 서비스에 이 사용자로 요청하면 true. 보통 true |
| `backend_auth` | 서버 자신이 클러스터에 로그인하는 방식: kerberos 또는 basic |
| `services` | 도구가 켜져 있는 서비스: impala, ranger, atlas, semantic_search |

**예시**

인자:

```json
{}
```

결과:

```json
{
  "user": "analyst",
  "profile": {},
  "impersonation": true,
  "backend_auth": "kerberos",
  "services": ["impala", "ranger", "atlas", "semantic_search"]
}
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Who am I*

Report the authenticated user this session runs as and which services are available.

</details>

<a id="impala"></a>

## Impala

### impala_list_databases

사용자에게 보이는 Impala 데이터베이스 목록입니다.

인자가 없습니다.

| 결과 항목 | 내용 |
|---|---|
| `databases` | 사용자가 볼 수 있는 데이터베이스 이름 |

**예시**

인자:

```json
{}
```

결과:

```json
{"databases": ["default", "sales"]}
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*List Impala databases*

List the Impala databases visible to the calling user.

</details>

### impala_list_tables

데이터베이스의 테이블 목록입니다. 데이터베이스를 주지 않으면 설정의 기본 데이터베이스(`IMPALA_DATABASE`)를 봅니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `database` | 문자열 | `""` | 목록을 볼 데이터베이스. 비우면 설정의 기본 데이터베이스(`IMPALA_DATABASE`) |

| 결과 항목 | 내용 |
|---|---|
| `database` | 목록을 본 데이터베이스 |
| `tables` | 사용자가 볼 수 있는 테이블과 뷰의 이름 |

**예시**

인자:

```json
{"database": "sales"}
```

결과:

```json
{"database": "sales", "tables": ["customers", "orders"]}
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*List Impala tables*

List the tables in an Impala database that the calling user may see. Defaults to the configured database.

</details>

### impala_describe_table

테이블의 컬럼 이름, 형식, 설명을 돌려줍니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `table` | 문자열 | 필수 | 테이블 이름 |
| `database` | 문자열 | `""` | 테이블이 있는 데이터베이스. 비우면 설정의 기본 데이터베이스 |

| 결과 항목 | 내용 |
|---|---|
| `database` | 테이블이 있는 데이터베이스 |
| `table` | 테이블 |
| `columns` | 컬럼마다 하나: name, type, comment |

**예시**

인자:

```json
{"table": "orders"}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Describe an Impala table*

Return column names, types and comments of an Impala table.

</details>

### impala_execute_query

읽기 전용 SQL 한 문장을 사용자 권한으로 실행합니다. SELECT, WITH, SHOW, DESCRIBE, EXPLAIN만 받습니다. Ranger의 행 필터와 컬럼 마스킹이 그대로 적용되고, 사이트의 결과 정책이 있으면 그 뒤에 적용됩니다. `limit`이 0이면 `QUERY_DEFAULT_LIMIT`만큼, 크게 줘도 `QUERY_MAX_LIMIT`까지입니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `query` | 문자열 | 필수 | 읽는 SQL 한 문장: SELECT, WITH, SHOW, DESCRIBE, EXPLAIN |
| `limit` | 정수 | `0` | 돌려받을 최대 행 수. 0이면 서버 기본값(`QUERY_DEFAULT_LIMIT`). `QUERY_MAX_LIMIT`을 넘지 못함 |

| 결과 항목 | 내용 |
|---|---|
| `columns` | 컬럼 이름, 순서대로 |
| `rows` | 행 목록. 행 하나는 `columns` 순서의 값 목록 |
| `row_count` | `rows`에 들어 있는 행 수 |
| `truncated` | 돌려준 것보다 행이 더 있으면 true |
| `duration_ms` | Impala가 걸린 시간(밀리초) |
| `size_limited` | 값이나 행을 크기 한도에 맞춰 잘랐을 때만: values_cut과 value_limit_chars, rows_dropped와 result_limit_chars |
| `notices` | 결과 정책이 무언가를 했을 때만: {code, text} 목록. 코드는 아래 '안내와 거절 코드'에 있음 |
| `notice` | `notices`의 문장을 하나로 이은 글 |
| `suppressed_rows` | 결과 정책이 행을 뺐을 때만: 뺀 행 수 |
| `policy` | 결과 정책이 무언가를 했을 때만: 정책마다 한 일. 실행한 조회문이 요청한 것과 다르면 `executed_statement`도 들어감 |

**예시**

인자:

```json
{
  "query": "SELECT region, count(*) AS orders, sum(amount) AS amount FROM sales.orders WHERE order_dt >= '2026-01-01' GROUP BY region ORDER BY amount DESC",
  "limit": 10
}
```

결과:

```json
{
  "columns": ["region", "orders", "amount"],
  "rows": [["east", 5210, "1843200.50"], ["west", 4875, "1620045.00"], ["north", 4306, "1198730.25"]],
  "row_count": 3,
  "truncated": false,
  "duration_ms": 412
}
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Run a read-only Impala query*

Run one read-only SQL statement (SELECT, WITH, SHOW, DESCRIBE, EXPLAIN) on Impala as the calling user.

Ranger row filters and column masks for that user apply. Returns columns, rows, row_count and `truncated` (true when more rows existed than `limit`). `limit` defaults to the server setting.

</details>

### impala_explain_query

조회문을 실행하지 않고 Impala의 실행 계획만 돌려줍니다. 틀린 컬럼·테이블 이름을 실행 전에 확인하거나, 조회가 느린 까닭을 볼 때 씁니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `query` | 문자열 | 필수 | SELECT 문, 또는 WITH ... SELECT |

| 결과 항목 | 내용 |
|---|---|
| `plan` | Impala의 실행 계획. 단계마다 한 줄인 글 |

**예시**

인자:

```json
{"query": "SELECT region, sum(amount) FROM sales.orders GROUP BY region"}
```

결과:

```json
{"plan": "(글, 아래에 있음)"}
```

`plan`의 글:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Explain an Impala query*

Return Impala's plan for a SELECT statement without running it.

Use it to check a statement before running it (a wrong column or table name fails here, and costs nothing), and to see why a query is slow: which tables are scanned, how they are joined, and the memory estimate.

</details>

### impala_get_table_details

테이블의 상세 정보입니다: 파티션 컬럼, 테이블 종류와 파일 형식, Iceberg 여부, 마지막 통계 기준의 행 수와 크기, 속성. `column_stats`, `partitions`, `history`를 켜면 조회문을 하나씩 더 실행해 그 정보를 붙입니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `table` | 문자열 | 필수 | 테이블 이름 |
| `database` | 문자열 | `""` | 테이블이 있는 데이터베이스. 비우면 설정의 기본 데이터베이스 |
| `column_stats` | 참/거짓 | `false` | 컬럼별 고유 값 수, null 수, 크기도 함께 받음(COMPUTE STATS 기준. -1은 통계 없음) |
| `partitions` | 참/거짓 | `false` | 파티션 목록도 함께 받음: 파티션별 행 수와 파일 수(500개까지) |
| `history` | 참/거짓 | `false` | Iceberg 테이블의 스냅샷 이력도 함께 받음: 자료가 마지막으로 바뀐 때 |

| 결과 항목 | 내용 |
|---|---|
| `database` | 테이블이 있는 데이터베이스 |
| `table` | 테이블 |
| `columns` | 컬럼마다 하나: name, type, comment |
| `partition_columns` | 파티션 컬럼. 같은 모양 |
| `type` | Impala가 알려 주는 테이블 종류. 예: MANAGED_TABLE, EXTERNAL_TABLE |
| `iceberg` | Iceberg 테이블이면 true |
| `file_format` | 파일 형식. 예: parquet |
| `comment` | 테이블 설명 |
| `owner` | 소유자 |
| `created` | 만든 때. Impala가 적는 형식 그대로 |
| `location` | 파일이 있는 위치 |
| `rows` | 마지막 COMPUTE STATS 기준의 행 수. 통계를 낸 적이 없으면 -1 또는 null |
| `files` | 파일 수. 마지막 통계 기준 |
| `size_bytes` | 전체 크기(바이트). 마지막 통계 기준 |
| `stats_computed_at` | 통계를 마지막으로 낸 때(UTC) |
| `current_snapshot_at` | Iceberg: 현재 스냅샷이 쓰인 때(UTC) |
| `properties` | 테이블 속성. 아주 긴 값은 뺌 |
| `column_stats` | `column_stats`를 켰을 때만: 컬럼마다 하나. 항목 이름은 Impala의 것 그대로 |
| `partitions` | `partitions`를 켰을 때만: 파티션마다 하나, 500개까지. 항목 이름은 Impala의 것 그대로 |
| `partitions_truncated` | `partitions`를 켰을 때만: 500개보다 많으면 true |
| `history` | `history`를 켰을 때만: Iceberg 테이블의 스냅샷 이력. 다른 테이블은 null |

**예시**

인자:

```json
{"table": "orders"}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Get details of an Impala table*

Describe an Impala table beyond its columns: partition columns, table type and file format, whether it is an Iceberg table, row count and size as of the last statistics, when it was created, and its properties.

Optional parts, each one more statement:

```text
column_stats  distinct values, nulls and sizes per column (from COMPUTE STATS; -1 means not computed)
partitions    the partitions with their rows and files (up to 500)
history       the snapshots of an Iceberg table: when the data was last changed
```

</details>

<a id="ranger"></a>

## Ranger

### ranger_list_services

사용자에게 보이는 Ranger 서비스 목록입니다(예: cm_hive, cm_atlas).

인자가 없습니다.

| 결과 항목 | 내용 |
|---|---|
| `services` | 서비스마다 하나: id, name, type, enabled |

**예시**

인자:

```json
{}
```

결과:

```json
{
  "services": [
    {"id": 3, "name": "cm_hive", "type": "hive", "enabled": true},
    {"id": 5, "name": "cm_atlas", "type": "atlas", "enabled": true}
  ]
}
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*List Ranger services*

List Ranger policy services (for example cm_hive, cm_atlas) visible to the calling user.

</details>

### ranger_search_policies

Ranger 정책을 찾습니다. 서비스 하나 또는 전체에서, 이름·데이터베이스·테이블·사용자·그룹·종류·태그로 좁힙니다. 조건은 모두 선택이고, 여러 개를 주면 모두 맞는 것만 나옵니다. 정책마다 요약을 돌려주며, 전문은 `ranger_get_policy`로 봅니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `service_name` | 문자열 | `""` | 이 Ranger 서비스에서만 찾음(예: cm_hive). 비우면 전체 |
| `name_contains` | 문자열 | `""` | 정책 이름의 일부 |
| `database` | 문자열 | `""` | 이 데이터베이스에 걸린 정책 |
| `table` | 문자열 | `""` | 이 테이블에 걸린 정책 |
| `user` | 문자열 | `""` | 이 사용자를 직접 적은 정책 |
| `group` | 문자열 | `""` | 이 그룹을 직접 적은 정책 |
| `policy_type` | 문자열 | `""` | "access", "masking", "row_filter" 가운데 하나 |
| `tag` | 문자열 | `""` | 이 Atlas 분류에 대한 태그 기반 정책 |
| `limit` | 정수 | `50` | 돌려받을 최대 정책 수(1~500) |
| `offset` | 정수 | `0` | 시작할 자리. 다음 쪽을 볼 때 씀 |

| 결과 항목 | 내용 |
|---|---|
| `service` | 찾아본 서비스. 전체면 null |
| `total` | 조건에 맞는 정책 수(모든 쪽을 합한 수) |
| `offset` | 이 쪽이 시작하는 자리 |
| `policies` | 정책마다 요약 하나: id, name, service, type(access, masking, row_filter), enabled, description, resources, items(정책 항목 수), users, groups, roles(이름은 각각 50개까지) |

**예시**

인자:

```json
{"database": "sales", "policy_type": "row_filter"}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Search Ranger policies*

Search Ranger policies, in one service or in all of them. Filters are optional and combined with AND.

policy_type is "access", "masking" or "row_filter". `user` and `group` find the policies that name them directly. `tag` finds the tag-based policies for an Atlas classification. Returns a summary per policy with the users, groups and roles it names; use ranger_get_policy for the full definition. `total` counts every match; page through them with `offset`.

</details>

### ranger_get_policy

정책 하나의 전문을 번호로 가져옵니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `policy_id` | 정수 | 필수 | 정책 번호. `ranger_search_policies` 결과의 `id` |

**결과**: Ranger가 주는 정책 기록 그대로입니다: id, name, service, policyType, isEnabled, resources, policyItems, denyPolicyItems, rowFilterPolicyItems, dataMaskPolicyItems 등

**예시**

인자:

```json
{"policy_id": 413}
```

결과:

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

서비스가 주는 기록을 줄인 견본입니다. 실제 기록에는 항목이 더 있습니다.

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Get a Ranger policy*

Return the full definition of a Ranger policy by its numeric id.

</details>

### ranger_get_user_roles

사용자가 가진 Ranger 역할입니다. 사용자를 주지 않으면 본인입니다. 다른 사람을 보려면 Ranger 관리자 권한이 필요합니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `user` | 문자열 | `""` | 누구의 역할인지. 비우면 본인. 다른 사람을 보려면 Ranger 관리자 권한이 필요 |

| 결과 항목 | 내용 |
|---|---|
| `user` | 역할을 가진 사용자 |
| `roles` | 사용자가 가진 Ranger 역할 이름(정렬됨) |

**예시**

인자:

```json
{}
```

결과:

```json
{"user": "analyst", "roles": ["audit_readers", "sales_readers"]}
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Get the Ranger roles of a user*

List the Ranger roles a user holds. Policies may grant access to a role instead of to users and groups.

Defaults to the calling user. Looking up somebody else takes administrator rights in Ranger.

</details>

### ranger_search_access_audits

Ranger 접근 감사 기록을 최신순으로 찾습니다: 누가 무엇에 접근했고 허용됐는지 거부됐는지. Ranger의 감사 조회 권한이 필요합니다. `limit`을 1로 주면 `total`로 건수만 알 수 있습니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `user` | 문자열 | `""` | 누구의 접근을 찾을지 |
| `service_name` | 문자열 | `""` | Ranger 서비스(예: cm_hive) |
| `access_result` | 문자열 | `""` | "allowed"(허용) 또는 "denied"(거부) |
| `start_date` | 문자열 | `""` | 이 날부터. YYYY-MM-DD로 적음 |
| `end_date` | 문자열 | `""` | 이 날까지. YYYY-MM-DD로 적음 |
| `resource` | 문자열 | `""` | 데이터베이스, 또는 데이터베이스.테이블 |
| `access_type` | 문자열 | `""` | 한 일(예: select) |
| `exclude_service_users` | 참/거짓 | `false` | 클러스터 서비스 자신의 계정은 뺌 |
| `limit` | 정수 | `50` | 돌려받을 최대 기록 수(1~500) |
| `offset` | 정수 | `0` | 시작할 자리. 다음 쪽을 볼 때 씀 |

| 결과 항목 | 내용 |
|---|---|
| `total` | 조건에 맞는 기록 수(모든 쪽을 합한 수) |
| `audits` | 기록마다 하나(최신순). 항목 이름은 Ranger의 것 그대로: eventTime, requestUser, repoName, resourcePath, resourceType, accessType, accessResult(1 허용, 0 거부), policyId, clientIP, aclEnforcer, requestData |

**예시**

인자:

```json
{"access_result": "denied", "start_date": "2026-12-01", "limit": 2}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Search Ranger access audits*

Search Ranger data-access audit records (who accessed what, allowed or denied), newest first.

`user` is whose access to look for. access_result is "allowed" or "denied". Dates are YYYY-MM-DD. `resource` is a database or database.table. access_type is what was done (for example select). exclude_service_users leaves out the accounts of the cluster's own services. `total` counts every match: with limit 1 this answers "how many". Needs audit read permission in Ranger.

</details>

### ranger_search_changes

Ranger에서 일어난 변경 이력을 최신순으로 찾습니다: 누가 언제 무엇을 만들고 고치고 지웠는지. 기록에 있는 `transaction_id`를 다시 주면 그 변경의 항목별 이전 값과 새 값을 봅니다. 관리자 또는 감사자 권한이 필요합니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `object_type` | 문자열 | `"policy"` | "policy", "service", "user", "group" 가운데 하나. 비우면 전부 |
| `action` | 문자열 | `""` | "create", "update", "delete" 가운데 하나 |
| `changed_by` | 문자열 | `""` | 바꾼 사람 |
| `start_date` | 문자열 | `""` | 이 날부터. YYYY-MM-DD로 적음 |
| `end_date` | 문자열 | `""` | 이 날까지. YYYY-MM-DD로 적음 |
| `transaction_id` | 문자열 | `""` | 변경 기록 하나의 transaction_id. 주면 그 변경을 항목별로 돌려줌 |
| `limit` | 정수 | `50` | 돌려받을 최대 기록 수(1~500) |
| `offset` | 정수 | `0` | 시작할 자리. 다음 쪽을 볼 때 씀 |

| 결과 항목 | 내용 |
|---|---|
| `total` | 조건에 맞는 변경 기록 수(모든 쪽을 합한 수). `transaction_id`를 주면 없음 |
| `offset` | 이 쪽이 시작하는 자리. `transaction_id`를 주면 없음 |
| `changes` | `transaction_id` 없이 부르면 변경마다 하나(최신순): time, changed_by, action, object_type, object_id, object_name, transaction_id. `transaction_id`를 주면 바뀐 항목마다 하나이고 이름은 Ranger의 것 그대로: createDate, owner, objectName, action, attributeName, previousValue, newValue |
| `transaction_id` | `transaction_id`를 줬을 때만: 요청한 그 번호 |

**예시**

인자:

```json
{"object_type": "policy", "limit": 2}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Search changes made in Ranger*

Search the record of changes made in Ranger (who created, updated or deleted what, and when), newest first.

object_type is "policy", "service", "user", "group", or empty for everything. action is "create", "update" or "delete". Dates are YYYY-MM-DD. Each record has a transaction_id: give it back in `transaction_id` to see what the change was, field by field (previous and new value). Needs administrator or auditor rights.

</details>

<a id="atlas"></a>

## Atlas

### atlas_get_ontology

데이터베이스의 업무 온톨로지를 Atlas에서 읽어 한 문서로 돌려줍니다: 테이블과 컬럼의 설명·분류·연결된 용어, 그리고 업무 용어집(개념, 지표와 계산식, 규칙, 기간 표현, 동의어). 업무 질문에 SQL을 쓰기 전에 먼저 부르는 도구입니다. 문서는 잠시 보관되며(`ONTOLOGY_CACHE_SECONDS`), `refresh`를 켜면 지금 다시 읽습니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `database` | 문자열 | `""` | 설명할 데이터베이스. 비우면 설정의 기본 데이터베이스 |
| `include_provenance` | 참/거짓 | `false` | 용어 정의에서 출처를 적은 줄(출처, 근거 문장)도 남김. 켜지 않으면 뺌 |
| `refresh` | 참/거짓 | `false` | 보관해 둔 문서를 쓰지 않고 지금 Atlas를 다시 읽음 |

| 결과 항목 | 내용 |
|---|---|
| `database` | 문서가 설명하는 데이터베이스 |
| `glossaries` | 쓰인 용어집 이름 |
| `tables` | 문서에 담긴 테이블 수 |
| `columns` | 컬럼 수 |
| `terms` | 용어 수 |
| `codes` | 코드 값 수(`ONTOLOGY_CODE_TABLE`에서 읽음) |
| `restricted_tables` | 사이트가 제한으로 정한 분류가 붙은 테이블 수 |
| `ontology` | 문서 본문(글) |

**예시**

인자:

```json
{}
```

결과:

```json
{
  "database": "sales",
  "glossaries": ["Business"],
  "tables": 2,
  "columns": 9,
  "terms": 2,
  "codes": 0,
  "restricted_tables": 0,
  "ontology": "(글, 아래에 있음)"
}
```

`ontology`의 글:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Get the business ontology*

Return the business ontology of a database from Atlas as one document: every table and column with its description, classifications and linked glossary terms, and the business glossary (concepts, metrics with formulas and filters, rules, period expressions, synonyms).

Call this FIRST, before writing SQL for any business question, and build the SQL from these definitions rather than from column names alone. Defaults to the configured database. The document is kept for a short time; `refresh` reads Atlas again now (use it right after the glossary or the tables changed).

</details>

### atlas_search_entities

Atlas 카탈로그를 찾습니다. 검색어, 엔티티 종류, 분류(태그) 가운데 하나 이상을 줍니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `query` | 문자열 | `""` | 찾을 글 |
| `type_name` | 문자열 | `""` | 엔티티 종류(예: iceberg_table) |
| `classification` | 문자열 | `""` | 엔티티에 붙은 분류(태그) |
| `limit` | 정수 | `25` | 돌려받을 최대 엔티티 수(1~200) |
| `offset` | 정수 | `0` | 시작할 자리. 다음 쪽을 볼 때 씀 |

| 결과 항목 | 내용 |
|---|---|
| `approximate_count` | 맞는 엔티티 수의 어림값(Atlas의 추정) |
| `entities` | 엔티티마다 요약 하나: guid, type, name, qualified_name, status, classifications, terms |

**예시**

인자:

```json
{"classification": "PII"}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Search the Atlas catalog*

Search the Atlas catalog. Give a free-text query, an entity type, a classification (tag), or a combination.

Tables are hive_table or iceberg_table (an Iceberg table is not a hive_table), columns hive_column or iceberg_column. To work with one table whose name is known, atlas_get_entity, atlas_get_lineage and atlas_get_entity_audit take `table` directly.

</details>

### atlas_get_entity

엔티티 하나를 속성, 분류, 용어와 함께 돌려줍니다. guid로, 또는 테이블 이름으로, 또는 종류와 정식 이름(qualified_name)으로 찾습니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `guid` | 문자열 | `""` | 엔티티의 guid |
| `type_name` | 문자열 | `""` | 엔티티 종류(예: hive_table). qualified_name과 함께 줌 |
| `qualified_name` | 문자열 | `""` | 엔티티의 정식 이름(예: db.table@cluster). type_name과 함께 줌 |
| `table` | 문자열 | `""` | 테이블 이름. guid 대신 줌 |
| `database` | 문자열 | `""` | 그 테이블의 데이터베이스. 비우면 설정의 기본 데이터베이스 |

**결과**: Atlas가 주는 엔티티 기록 그대로입니다: guid, typeName, status, attributes, classifications, meanings(용어), relationshipAttributes 등

**예시**

인자:

```json
{"table": "customers"}
```

결과:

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

서비스가 주는 기록을 줄인 견본입니다. 실제 기록에는 항목이 더 있습니다.

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Get an Atlas entity*

Return an Atlas entity with its attributes, classifications and glossary terms.

Look it up by guid; by `table` (and `database`, which defaults to the configured one); or by type_name plus qualified_name (for example hive_table and db.table@cluster).

</details>

### atlas_get_lineage

엔티티의 리니지 그래프입니다: 데이터가 어디서 오는지(INPUT), 어디로 가는지(OUTPUT), 또는 둘 다(BOTH). guid나 테이블 이름으로 지정합니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `guid` | 문자열 | `""` | 엔티티의 guid |
| `direction` | 문자열 | `"BOTH"` | INPUT(자료가 오는 곳), OUTPUT(가는 곳), BOTH(둘 다) |
| `depth` | 정수 | `3` | 몇 단계까지 따라갈지(1~10) |
| `table` | 문자열 | `""` | 테이블 이름. guid 대신 줌 |
| `database` | 문자열 | `""` | 그 테이블의 데이터베이스. 비우면 설정의 기본 데이터베이스 |

| 결과 항목 | 내용 |
|---|---|
| `base_guid` | 그래프의 기준 엔티티 |
| `entities` | 그래프에 있는 엔티티(guid별). 각각 요약: guid, type, name, qualified_name, status, classifications, terms |
| `relations` | 그래프의 선: {from, to}. 둘 다 guid |

**예시**

인자:

```json
{"table": "orders", "direction": "INPUT", "depth": 1}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Get the lineage of an Atlas entity*

Return the lineage graph of an Atlas entity: where its data comes from (INPUT), where it goes (OUTPUT), or BOTH. Name the entity by guid, or a table by `table` (and `database`).

</details>

### atlas_get_entity_audit

엔티티에 일어난 변경을 최신순으로 돌려줍니다: 누가 언제 분류(태그)를 붙이거나 떼고, 속성을 고치고, 용어를 연결했는지.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `guid` | 문자열 | `""` | 엔티티의 guid |
| `table` | 문자열 | `""` | 테이블 이름. guid 대신 줌 |
| `database` | 문자열 | `""` | 그 테이블의 데이터베이스. 비우면 설정의 기본 데이터베이스 |
| `limit` | 정수 | `25` | 돌려받을 최대 변경 수(1~200) |

| 결과 항목 | 내용 |
|---|---|
| `guid` | 엔티티 |
| `events` | 변경마다 하나(최신순): time(UTC), user, action, details(앞 500자) |

**예시**

인자:

```json
{"table": "customers", "limit": 2}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Get the change history of an Atlas entity*

Return what was changed on an Atlas entity, by whom and when, newest first: classifications (tags) added or removed, attributes and business metadata updated, glossary terms assigned.

Name the entity by guid, or a table by `table` (and `database`).

</details>

### atlas_list_classifications

Atlas에 정의된 분류(태그) 종류의 목록입니다.

인자가 없습니다.

| 결과 항목 | 내용 |
|---|---|
| `classifications` | 분류 종류의 이름(정렬됨) |

**예시**

인자:

```json
{}
```

결과:

```json
{"classifications": ["FINANCE", "PII"]}
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*List Atlas classifications*

List the classification (tag) types defined in Atlas.

</details>

### atlas_list_glossaries

Atlas 업무 용어집의 목록과 용어 수입니다.

인자가 없습니다.

| 결과 항목 | 내용 |
|---|---|
| `glossaries` | 용어집마다 하나: guid, name, description, terms(용어 수) |

**예시**

인자:

```json
{}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*List Atlas glossaries*

List Atlas business glossaries with their term counts.

</details>

### atlas_list_glossary_terms

용어집 하나의 용어 목록입니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `glossary_guid` | 문자열 | 필수 | 용어집의 guid. `atlas_list_glossaries`에서 얻음 |
| `limit` | 정수 | `100` | 돌려받을 최대 용어 수(1~500) |
| `offset` | 정수 | `0` | 시작할 자리. 다음 쪽을 볼 때 씀 |

| 결과 항목 | 내용 |
|---|---|
| `terms` | 용어마다 하나: guid, name, description, assigned_entities(연결된 수) |

**예시**

인자:

```json
{"glossary_guid": "2f9b6f0e-4f1d-4a7b-9d3e-6c5a1b2e8f10"}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*List the terms of an Atlas glossary*

List the terms of an Atlas glossary.

</details>

### atlas_get_glossary_term

용어 하나의 전문입니다: 정의, 속한 카테고리, 관련 용어, 연결된 테이블과 컬럼(100개까지).

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `term_guid` | 문자열 | 필수 | 용어의 guid. `atlas_list_glossary_terms`에서 얻음 |

| 결과 항목 | 내용 |
|---|---|
| `guid` | 용어 |
| `name` | 이름 |
| `qualified_name` | 용어집을 붙인 이름. 이름@용어집 |
| `description` | 짧은 설명 |
| `definition` | 긴 설명. 정의 전문 |
| `categories` | 용어가 속한 카테고리 이름 |
| `classifications` | 용어에 붙은 분류 이름 |
| `related` | 관련 용어 이름을 종류별로(synonyms, antonyms, seeAlso, preferredTerms, replacedBy, classifies, isA). 있는 종류만 |
| `assigned_entities` | 용어가 연결된 테이블과 컬럼, 100개까지: guid, type, name |
| `assigned_total` | 연결된 전체 수 |

**예시**

인자:

```json
{"term_guid": "941458b3-d1e2-40ad-af45-bd58ae980564"}
```

결과:

```json
{
  "guid": "941458b3-d1e2-40ad-af45-bd58ae980564",
  "name": "net sales",
  "qualified_name": "net sales@Business",
  "description": "sales after returns",
  "definition": "(글, 아래에 있음)",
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

`definition`의 글:

```text
formula: sum(amount) - sum(returned_amount)
filter: orders that were not cancelled
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Get an Atlas glossary term*

Return one glossary term in full: its definition, the categories it is in, the terms related to it, and the tables and columns it is assigned to (up to 100).

</details>

<a id="semantic_search"></a>

## Semantic Search

### semantic_search_list_indices

이름 패턴에 맞는 Semantic Search(OpenSearch) 인덱스의 목록과 문서 수입니다. 목록에 나온다고 읽을 수 있다는 뜻은 아닙니다. 읽기 권한은 검색할 때 Ranger가 정합니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `pattern` | 문자열 | `"*"` | 인덱스 이름, `*`를 쓴 패턴(예: "docs-\*"), 또는 쉼표로 이은 여러 개 |
| `limit` | 정수 | `100` | 돌려받을 최대 인덱스 수(1~500) |

| 결과 항목 | 내용 |
|---|---|
| `indices` | 인덱스마다 하나: index(이름), documents(인덱스 전체의 문서 수이고 사용자가 읽을 수 있는 수가 아님. 통계를 볼 권한이 없으면 null) |
| `total` | 패턴에 맞는 인덱스 수 |
| `truncated` | 돌려준 것보다 더 있으면 true |
| `hidden` | 사이트가 목록에서 빼는 인덱스(`SEMANTIC_SEARCH_HIDDEN_INDICES`)가 있을 때만: 뺀 수 |

**예시**

인자:

```json
{}
```

결과:

```json
{
  "indices": [{"index": "docs-handbook", "documents": 1250}, {"index": "docs-policies", "documents": 86}],
  "total": 2,
  "truncated": false,
  "hidden": 1
}
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*List Semantic Search indices*

List the Semantic Search (OpenSearch) indices whose name matches a pattern, with their document counts.

`pattern` is a name with \* (for example "docs-\*"). Being listed does not mean the calling user may read an index: Ranger decides that when they search. `documents` is the size of the index, not how many of them the user may read; semantic_search_count_documents gives that. `hidden` counts the indices this site keeps out of lists (its own logs, for example); they are not documents to search.

</details>

### semantic_search_describe_index

인덱스의 필드 목록입니다: 이름과 형식, 벡터 필드는 차원. 질의를 쓰기 전에 봅니다. 키워드 질의는 글 필드에, 의미(neural) 질의는 벡터 필드에 씁니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `index` | 문자열 | 필수 | 인덱스 이름, `*`를 쓴 패턴, 또는 쉼표로 이은 여러 개 |

| 결과 항목 | 내용 |
|---|---|
| `indices` | 인덱스 20개까지. 각각 index(이름)와 fields. fields는 필드마다 name, type이고, 벡터 필드는 vector(true)와 인덱스에 정해져 있으면 dimension, model_id |
| `total` | 맞는 인덱스 수 |
| `truncated` | 20개보다 많으면 true |

**예시**

인자:

```json
{"index": "docs-handbook"}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Describe a Semantic Search index*

Describe the fields of a Semantic Search index: name and type, and for a vector field its dimension.

Read this before writing a query: a keyword query goes to a text field, a semantic (neural) query to a vector field.

</details>

### semantic_search_query_documents

OpenSearch 질의로 인덱스의 문서를 사용자 권한으로 찾습니다. 키워드(`match`), 의미(`neural`), 혼합(`hybrid`) 질의를 받습니다. 어느 인덱스와 어느 문서를 읽을 수 있는지는 Ranger가 정합니다. 건수는 `SEMANTIC_SEARCH_MAX_HITS`까지이고, 임베딩 값은 결과에서 뺍니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `index` | 문자열 | 필수 | 찾을 인덱스: 이름, `*`를 쓴 패턴, 또는 쉼표로 이은 여러 개 |
| `query` | 객체 | 필수 | OpenSearch 검색 본문에서 "query" 아래에 들어가는 객체 |
| `limit` | 정수 | `10` | 돌려받을 문서 수. `SEMANTIC_SEARCH_MAX_HITS`를 넘지 못함 |
| `fields` | 문자열 목록 | `null` | 문서마다 돌려받을 필드. 주지 않으면 전부 |

| 결과 항목 | 내용 |
|---|---|
| `total` | 맞는 문서 수. OpenSearch가 센 데까지 |
| `total_is_lower_bound` | OpenSearch가 세다가 멈췄으면 true. 적어도 `total`건이라는 뜻 |
| `duration_ms` | 검색에 걸린 시간(밀리초) |
| `timed_out` | 시간이 다 되어 그때까지 찾은 것만 돌려줬으면 true |
| `hits` | 문서 목록(잘 맞는 순): index, id, score, source(문서의 필드. 임베딩은 뺌) |

**예시**

인자:

```json
{"index": "docs-handbook", "query": {"match": {"content": "annual leave"}}, "limit": 2}
```

결과:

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

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Search documents in Semantic Search*

Search the documents of a Semantic Search index with an OpenSearch query, as the calling user.

Ranger decides which indices and which documents the user may read. `query` is what goes under "query" in a search body:

```text
{"match": {"content": "annual leave"}}                                   keyword search
{"neural": {"embedding": {"query_text": "annual leave", "k": 10}}}       semantic search on a vector field
{"hybrid": {"queries": [{"match": {...}}, {"neural": {...}}]}}           both together
```

A neural query also needs "model_id" unless the index sets a default model. A hybrid query needs a search pipeline set as the default of the index. `limit` is how many documents come back, `fields` what comes back of each. Embeddings are left out of the result.

</details>

### semantic_search_count_documents

질의에 맞는 문서 수입니다. 질의를 주지 않으면 전체를 셉니다. 사용자가 읽을 수 있는 문서만 셉니다.

| 인자 | 형식 | 기본값 | 설명 |
|---|---|---|---|
| `index` | 문자열 | 필수 | 셀 인덱스: 이름, `*`를 쓴 패턴, 또는 쉼표로 이은 여러 개 |
| `query` | 객체 | `null` | OpenSearch 질의. `semantic_search_query_documents`와 같은 형식. 주지 않으면 모든 문서 |

| 결과 항목 | 내용 |
|---|---|
| `index` | 요청한 인덱스 이름 그대로 |
| `count` | 맞는 문서 수. 사용자가 읽을 수 있는 것 가운데 |

**예시**

인자:

```json
{"index": "docs-handbook", "query": {"match": {"content": "annual leave"}}}
```

결과:

```json
{"index": "docs-handbook", "count": 37}
```

<details>
<summary>AI 클라이언트가 읽는 설명 (원문)</summary>

*Count documents in Semantic Search*

Count the documents of a Semantic Search index that match an OpenSearch query; all of them without one.

</details>

<a id="codes"></a>

## 안내와 거절 코드

- 거절은 호출이 실패합니다. 오류 글이 `refused[코드]: 문장`으로 끝나고, 그 앞에 MCP 라이브러리가 붙이는 말(`Error executing tool <도구 이름>: `)이 옵니다.
- 안내는 바뀐 결과 안에 들어 있습니다. `notices`에 `{code, text}`가 하나씩 들어가고, `notice`는 그 문장을 하나로 이은 글입니다.
- 클라이언트는 코드를 보고 판단합니다. 문장은 요청한 사람에게 보여 주는 용도이고, 그대로 보여 줘도 됩니다.
- `small_count` 코드는 같은 이름의 기본 결과 정책이 내는 것이고, 사이트가 그 정책을 켰을 때만 나옵니다. 사이트 전용 정책은 자기 코드를 씁니다.

| 코드 | 종류 | 뜻 | 문장 |
|---|---|---|---|
| `query.single_statement` | 거절 | 조회문을 여러 개 보냈습니다. 한 번에 하나만 실행합니다. | 한 번에 조회문 하나만 실행할 수 있습니다. |
| `query.read_only` | 거절 | 쓰거나 고치거나 지우는 문장입니다. 읽는 문장만 실행합니다. | 자료를 입력·수정·삭제하거나 구조를 바꾸는 요청은 실행하지 않습니다. 조회만 할 수 있습니다. |
| `query.unreadable` | 거절 | 따옴표나 주석이 닫히지 않아 조회문을 읽을 수 없습니다. | 조회문을 읽을 수 없습니다. 따옴표나 주석이 닫혔는지 확인해 주세요. |
| `query.timeout` | 거절 | 조회가 `IMPALA_TIMEOUT_SECONDS`보다 오래 걸려 Impala가 중단했습니다. | 조회 시간이 제한을 넘어 중단했습니다. 조건을 좁혀 다시 요청해 주세요. |
| `server.rate_limited` | 거절 | 한 사용자가 1분에 `RATE_LIMIT_PER_MINUTE`보다 많이 불렀습니다. 어느 도구에서나 날 수 있습니다. | 요청이 너무 많습니다. 잠시 후 다시 시도해 주세요. |
| `small_count.below_minimum` | 안내 | 조건에 맞는 고객이 기준보다 적습니다. 행을 돌려주지 않습니다. | 고객 수가 {n}명 미만으로 좁혀지는 결과는 제공할 수 없습니다. |
| `small_count.suppressed` | 안내 | 고객 수가 기준보다 적은 행을 뺐습니다. 나머지 행은 돌려줍니다. | 고객 수가 {n}명 미만으로 좁혀지는 결과는 제공할 수 없습니다. 해당하는 {rows}개 항목은 표시하지 않았습니다. |
| `small_count.detail` | 안내 | 고객 한 명 단위의 행인데, 이 계정은 집계만 볼 수 있습니다. 행을 돌려주지 않습니다. | 이 계정은 고객 단위 상세를 조회할 수 없고, 고객 {n}명 이상이 포함된 집계 결과만 조회할 수 있습니다. |
| `small_count.unverifiable` | 거절 | 행마다 고객 수를 확인할 수 없는 형태의 조회문입니다. 실행하지 않았습니다. | 이 계정은 집계 결과만 조회할 수 있으며, 결과마다 해당 고객 수를 확인할 수 있어야 합니다. 요청하신 형태는 고객 수를 확인할 수 없어 조회하지 않았습니다. 집계 기준을 단순하게 바꿔 다시 요청해 주세요. |
| `small_count.difference` | 안내 | 같은 사용자의 앞선 결과와 견주면 기준 미만 집단의 값을 알 수 있게 됩니다. 행을 돌려주지 않습니다. | 앞선 조회 결과와 비교하면 고객 {n}명 미만 집단의 값을 계산할 수 있게 되어 이 조회는 제공할 수 없습니다. |
| `small_count.whole` | 안내 | 기준 미만인 묶음이 있는데, 조회문에 그 값을 계산할 수 있게 하는 합계나 비중이 함께 있습니다. 행을 돌려주지 않습니다. | 고객 {n}명 미만인 묶음이 있어 표시할 수 없는데, 이 조회에는 전체 합계나 비중처럼 그 값을 계산할 수 있게 하는 항목이 함께 있어 결과를 제공할 수 없습니다. 합계와 비중 없이 묶음별 값만 다시 요청해 주세요. |
| `small_count.identifier_columns` | 안내 | 고객을 식별하는 컬럼을 결과에서 뺐습니다. | 이 계정은 집계 결과만 조회할 수 있어, 고객 식별 정보가 담긴 항목({columns})은 표시하지 않았습니다. |
