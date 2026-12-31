# 설정

[문서 안내](README.md) | [English](../en/configuration.md)

설정은 파일에 적고, 실행할 때 `--env-file`로 알려 줍니다. 설치한 서버에서는 `conf/mcp/cloudera-mcp.env`입니다.
[mcp/deploy/cloudera-mcp.env.example](../../mcp/deploy/cloudera-mcp.env.example)에 서버가 읽는 설정이 모두 적혀 있습니다.
`cloudera-mcp setup`은 새 사이트가 정해야 하는 설정을 묻고, 클러스터에 확인한 뒤 이 파일을 써 줍니다. [설정 위저드](install.md#setup)를 보세요.

설정 파일에서 값 뒤에 ` #`로 시작하는 글은 주석이고, 값은 따옴표로 감싸 적어도 됩니다.
환경 변수에 이미 있는 이름은 파일의 같은 이름보다 먼저입니다. `--env-file`이 없으면 환경 변수 `CLOUDERA_MCP_ENV_FILE`에 적힌 파일을 읽습니다.
옛 이름의 설정이 남아 있으면 서버는 시작하지 않고 새 이름을 알려 줍니다.

| 설정 | 설명이 있는 문서 |
|---|---|
| 호출자 인증, 클러스터 인증, 로그인 서버 (`CALLER_AUTH`, `BACKEND_AUTH`, `OAUTH_*`) | [인증](authentication.md) |
| Semantic Search (`SEMANTIC_SEARCH_*`) | [Semantic Search](semantic-search.md) |
| 결과 정책 (`POLICY_FILE`) | [결과 정책](policies.md) |
| 감사 로그 (`AUDIT_LOG`, `AUDIT_LOG_ARGUMENTS`) | [운영](operations.md) |
| 원격 접속과 TLS (`MCP_HOST`, `MCP_TLS_CERT`, `MCP_TLS_KEY`) | [설치와 실행](install.md#service) |
| 그 밖의 설정 | 이 문서의 [그 밖의 설정](#other) |

<a id="limits"></a>

## 보호 한도

| 설정 | 기본값 | 동작 |
|---|---|---|
| `RATE_LIMIT_PER_MINUTE` | 300 | 한 사용자가 1분 동안 부를 수 있는 도구 호출 수입니다. 넘으면 `refused[server.rate_limited]`로 거절합니다. 0이면 제한하지 않습니다 |
| `AUTH_FAILURE_LIMIT`, `AUTH_FAILURE_WINDOW_SECONDS` | 10, 300 | 한 아이디로 300초 안에 비밀번호가 10번 틀리면, 남은 시간 동안 그 아이디의 로그인을 받지 않고 HTTP 429와 `Retry-After`를 돌려줍니다. 이때는 LDAP에 묻지 않으므로 LDAP 쪽 계정은 잠기지 않습니다. 이미 로그인해 쓰고 있는 사람은 길게는 `LDAP_CACHE_SECONDS` 동안 계속 쓸 수 있습니다. 0이면 세지 않습니다 |
| `KNOX_AUDIENCE` | 없음 | 비워 두면 이 Knox가 발급한 토큰을 용도와 관계없이 받습니다. 서버가 시작할 때 경고를 남깁니다 |
| `KNOX_LEEWAY_SECONDS` | 30 | 토큰 만료를 볼 때 허용하는 서버 간 시계 차이입니다 |
| `MCP_ALLOWED_HOSTS` | 없음 | 서버가 응답할 호스트 이름입니다(`mcp.example.com`, `mcp.example.com:*`). 적으면, 인증을 통과한 `/mcp` 요청 가운데 다른 `Host`로 온 것은 421로, `Origin` 헤더(브라우저)가 `MCP_ALLOWED_ORIGINS`에 없는 것은 403으로 거절합니다. 상태 확인 주소는 관계없이 응답합니다. `MCP_ALLOWED_ORIGINS`는 `MCP_ALLOWED_HOSTS` 없이는 아무 일도 하지 않습니다 |

## 조회 확인과 한도

`impala_execute_query`의 읽기 전용 검사는 실수 방지용입니다. 보안 경계는 Ranger입니다.
검사는 SQL을 낱말 단위로 읽습니다. `WITH ... INSERT`처럼 조회문으로 시작하는 쓰기 문장을 거절하고, 따옴표 안의 글자는 건드리지 않습니다.

조회 한도:

| 한도 | 설정 | 기본값 | 넘으면 |
|---|---|---|---|
| 실행 시간 | `IMPALA_TIMEOUT_SECONDS` (Impala에 `EXEC_TIME_LIMIT_S`로 전달) | 120초 | Impala가 조회를 중단하고 `query.timeout`으로 알립니다 |
| 행 수 | `QUERY_DEFAULT_LIMIT`, `QUERY_MAX_LIMIT` | 200, 5000 | 잘라 내고 `truncated: true` |
| 값 하나의 길이 | `QUERY_MAX_CELL_CHARS` | 10,000자 | 값을 자르고 `size_limited.values_cut`에 개수 |
| 결과 전체 크기 | `QUERY_MAX_RESULT_CHARS` | 2,000,000자 | 뒤쪽 행을 빼고 `size_limited.rows_dropped`에 개수 |

`IMPALA_QUERY_OPTIONS`로 모든 조회에 Impala 쿼리 옵션을 붙일 수 있습니다(예: `REQUEST_POOL=analysts,MEM_LIMIT=4g`).
여기에 `EXEC_TIME_LIMIT_S`를 적으면 `IMPALA_TIMEOUT_SECONDS` 대신 쓰이고, 0이면 시간 제한이 없어집니다.
Impala 코디네이터가 여러 대면 한 대에 연결하지 못할 때 다음 코디네이터로 넘어갑니다.

## 도구 끄기

`DISABLED_TOOLS`에 이름을 적은 도구는 등록되지 않습니다. `ranger_*`처럼 `*`를 써서 한 서비스의 도구를 한꺼번에 끌 수 있습니다.
어느 도구에도 맞지 않는 이름을 적으면 서버가 시작하지 않고 이유를 알려 줍니다.
모든 도구는 MCP 표준의 읽기 전용 표시(`readOnlyHint`)를 달고 있어, 클라이언트가 확인 없이 실행해도 되는 도구로 다룹니다.

<a id="other"></a>

## 그 밖의 설정

다른 문서에서 설명하지 않는 설정입니다.

| 설정 | 기본값 | 하는 일 |
|---|---|---|
| `MCP_HOST`, `MCP_PORT` | `127.0.0.1`, 8770 | 서버가 요청을 받는 주소와 포트 |
| `MCP_PUBLIC_URL` | 없음 | 클라이언트가 보는 이 서버의 주소(`https://mcp.example.com:8770`). `CALLER_AUTH=oauth`에 필요합니다 |
| `MCP_LOG_LEVEL` | `INFO` | 서버 로그를 얼마나 남길지 (표준 오류로 나가고, systemd에서는 저널에 남습니다) |
| `ALLOWED_USERS` | 없음 | 적으면 이 사용자만 부를 수 있습니다. 그 밖의 사용자는 로그인해도 HTTP 403을 받습니다 |
| `DEV_USER` | 없음 | `CALLER_AUTH=none`일 때 모든 요청이 실행되는 사용자 |
| `KNOX_JWKS_URL`, `KNOX_JWKS_FILE` | 없음 | Knox의 서명 키가 있는 곳. 주소, 또는 Knox에 닿지 못하는 서버를 위한 파일 |
| `KNOX_ISSUER` | `KNOXSSO` | Knox 토큰에 있어야 하는 발급자 |
| `KNOX_TOKEN_URL` | 없음 | Kerberos 티켓으로 Knox 토큰을 받는 주소. 서버가 부르지는 않고, 클라이언트에게 어디인지 알려 줍니다 |
| `LDAP_URL`, `LDAP_USER_DN_PATTERN` | 없음 | 디렉터리와, 아이디를 바인드할 이름으로 바꾸는 규칙(`{user}` 자리에 아이디가 들어감). `ldaps://`로 적으세요. `ldap://`이면 비밀번호가 암호화되지 않고 네트워크를 지납니다 |
| `LDAP_TIMEOUT_SECONDS`, `LDAP_CACHE_SECONDS` | 10, 300 | 디렉터리를 기다리는 시간과, 성공한 로그인을 기억하는 시간. 0이면 요청마다 디렉터리에 묻습니다 |
| `LDAP_PROFILE_ATTRIBUTES` | 없음 | 사용자 본인의 디렉터리 항목 가운데 `whoami`가 알려 줄 속성. `name=ldapAttribute`로 적습니다 |
| `KRB_KEYTAB`, `KRB_PRINCIPAL` | 없음 | 대리 계정의 keytab과 principal (`BACKEND_AUTH=kerberos`) |
| `KRB_CCACHE` | 계정의 홈 폴더 아래 | 서버가 자기 티켓을 두는 곳. 표준 배치에서는 `run/krb5cc_mcp`입니다 |
| `KRB_RENEW_SECONDS` | 14400 | keytab으로 새 티켓을 받는 간격 |
| `BACKEND_USER`, `BACKEND_PASSWORD_FILE` | 없음 | 서비스 계정과, 그 비밀번호가 든 파일 (`BACKEND_AUTH=basic`). `BACKEND_PASSWORD`는 비밀번호 자체이고 환경 변수로 줄 때 씁니다 |
| `IMPERSONATE` | `true` | `false`면 모든 호출이 요청한 사람이 아니라 서버 자신의 계정으로 실행되고, Ranger가 사용자를 구분하지 못합니다. `true`로 두세요 |
| `CA_BUNDLE` | 시스템의 인증서 | Knox, LDAP, Impala, Ranger, Atlas에 대해 믿을 인증서 (PEM) |
| `HTTP_TIMEOUT_SECONDS` | 30 | Ranger, Atlas, Knox, Semantic Search를 기다리는 시간 |
| `IMPALA_HOSTS`, `IMPALA_PORT` | 없음, 28000 | Impala 코디네이터들과 HiveServer2 HTTP 포트 |
| `IMPALA_HTTP_PATH`, `IMPALA_USE_SSL`, `IMPALA_KRB_SERVICE` | `cliservice`, `true`, `impala` | Impala에 연결하는 방법 |
| `IMPALA_DATABASE` | `default` | 호출에 데이터베이스가 없을 때 쓰는 데이터베이스 |
| `RANGER_URL`, `ATLAS_URL` | 없음 | Ranger Admin과 Atlas의 주소 |
| `QUERY_NOT_IN_NULL_GUARD` | `false` | `true`면 `x NOT IN (SELECT ...)`의 목록을 조회문 실행 전에 확인하고 빈 값을 뺍니다. 빈 값이 하나만 있어도 그런 조회문은 아무것도 돌려주지 않기 때문입니다. 실행되는 조회문이 바뀌며, 결과의 `policy.executed_statement`에 그 조회문이 나옵니다 |
| `SEMANTIC_SEARCH_MAX_HITS` | 50 | 검색 한 번이 돌려주는 문서 수의 상한 |

- 주소가 비어 있는 서비스는 빠지고, 그 도구는 제공되지 않습니다. `IMPALA_HOSTS`, `RANGER_URL`, `ATLAS_URL`, Semantic Search 주소 가운데 적어도 하나는 있어야 합니다.

**`atlas_get_ontology`의 문서.** 이 도구는 Atlas에서 문서 하나를 만듭니다. 데이터베이스의 테이블과 컬럼, 그 설명, 용어집의 용어, 분류가 들어갑니다.
서버는 클라이언트에게 업무 질문의 SQL을 쓰기 전에 이 문서를 읽으라고 안내합니다. 문서의 제목과 표지는 한국어로 적힙니다.

| 설정 | 기본값 | 하는 일 |
|---|---|---|
| `ONTOLOGY_GLOSSARIES` | 전부 | 읽을 용어집 |
| `ONTOLOGY_TABLE_TYPES` | `iceberg_table,hive_table` | 테이블로 보는 Atlas 유형 |
| `ONTOLOGY_EXCLUDE_TABLES` | 없음 | 문서에서 뺄 테이블 |
| `ONTOLOGY_RESTRICTED_CLASSIFICATIONS` | 없음 | 이 분류가 붙은 테이블은 컬럼 없이 "사용 금지"로 적습니다 |
| `ONTOLOGY_HIDDEN_CLASSIFICATION_PREFIXES` | 없음 | 이름이 이렇게 시작하는 분류는 문서에 넣지 않습니다 (예: `MASK_`) |
| `ONTOLOGY_CODE_TABLE` | 없음 | 문서에 더할 코드 값 테이블. `table:group_id,group_name,code,name,sort`로 적습니다 |
| `ONTOLOGY_CACHE_SECONDS` | 300 | 문서를 다시 만들기 전까지 보관하는 시간 |
