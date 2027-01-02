# 바뀐 내용

[English](CHANGELOG.md) | 한국어

MCP 서버(`cloudera-mcp`)의 바뀐 내용입니다. 웹 채팅(`cloudera-chat`)은 같은 버전 번호를 씁니다. 아직 공개 전이고, 바뀐 내용은 그 폴더에 따로 적습니다.

| 자리 | 올리는 때 |
|---|---|
| 앞자리 | 쓰는 쪽이 설정이나 코드를 고쳐야 하는 변경 |
| 가운데 | 새 기능. 쓰던 것은 그대로 동작 |
| 끝자리 | 고침 |

무엇을 바꾸면 앞자리를 올리는지는 [mcp/README.ko.md](mcp/README.ko.md)의 "이름 규칙과 약속"에 있습니다.

## 2.1.2 (2027-01-02)

올릴 때 할 일은 없습니다.

- **`--check`가 감사 로그 파일을 만들지 않습니다.** `AUDIT_LOG`가 설정되어 있으면 점검도 서버와 같은 방법으로 그 파일을 열었고, 그러면 아직 없던 파일이 만들어집니다. root로 돌리면 root의 파일이 남아, 서버 계정이 쓰지 못하고 서버가 시작하지 않았습니다. 이제 점검은 점검을 돌린 계정이 그 파일에 쓸 수 있는지만 보고 폴더를 그대로 둡니다. 전의 점검이 그런 파일을 남겼다면 서버가 시작할 때 그 파일을 알려 줍니다. 파일을 서버 계정의 것으로 바꾸거나, 비어 있으면 지우면 됩니다.
- **설정 위저드: 서버가 비밀번호로 접속하는 곳에서는 7단계가 Kerberos 티켓을 말하지 않습니다.** 표준 배치에서는 감사 로그와 티켓을 한 질문으로 물었습니다. 이제 정하려는 것만 묻습니다. 감사 로그, 티켓, 또는 둘 다입니다. 표준 배치 밖에서는 `AUDIT_LOG`와 `KRB_CCACHE`를 그대로 둔다고 했습니다. 비밀번호 방식에서는 파일에 남은 `KRB_CCACHE` 줄이 꺼지므로, 이제 `AUDIT_LOG`만 말합니다.
- **설정 위저드: "다시 입력합니다"를 "답을 다시 입력합니다"로 바꿨습니다.** 확인이 실패한 뒤의 선택지에서 "서비스 계정의 비밀번호를 다시 입력합니다" 바로 옆에 있어, 무엇을 다시 입력하는지 알 수 없었습니다.
- **설정 위저드: 비밀번호를 넣는 단계를 클러스터에서 돌려 보았습니다.** 서비스 계정의 아이디·비밀번호로 접속하는 방식(`BACKEND_AUTH=basic`)과 디렉터리 로그인 확인을, 나머지를 돌려 본 그 클러스터에서 맞는 비밀번호와 틀린 비밀번호로 돌렸습니다. 2.1.0과 2.1.1에서는 클러스터를 흉내 낸 테스트로만 돌렸습니다. 로그인 서버(`CALLER_AUTH=oauth`)는 지금도 그렇습니다. 비밀번호 방식에서 사용자 대리는 거절되는 것만 확인했습니다. 쓴 계정에 프록시 사용자 설정이 없었기 때문입니다. 비밀번호로 접속한 계정의 사용자 대리를 Ranger와 Atlas가 받아 주는지는 확인하지 못했습니다. [인증](docs/ko/authentication.md)에 적었습니다.

## 2.1.1 (2027-01-01)

올릴 때 할 일은 없습니다.

- **설정 위저드: Enter가 Knox 주소와 `MCP_HOST`를 바꾸지 않습니다.** 전에 설정한 서버에서 질문을 다시 거칠 때, 포트 없이 적힌 Knox 주소에 `:8443`이 붙었고 `MCP_HOST=::1`(또는 `localhost`)이 `127.0.0.1`로 바뀌었습니다. 이제 둘 다 파일에 적힌 대로 둡니다. 위저드는 쓰기 전에 보여 주는 목록에서 이 줄들을 바뀐 것으로 표시하고 있었습니다.
- **설정 위저드: 만들 수 없는 티켓 파일 폴더를 1단계 바로 뒤에 알립니다.** 전에는 그 사이의 질문을 다 지난 7단계에서 알렸습니다.
- **서버가 쓸 수 없는 곳.** 쓰려고 열 수 없는 감사 로그와, `KRB_CCACHE`가 없을 때 티켓 폴더를 만들 수 없는 홈 폴더를, 서버가 시작할 때와 `--check`에서 고칠 설정으로 알려 줍니다. 전에도 서버는 시작하지 않았지만 오류 추적(traceback)으로 끝났습니다. 위저드는 이것을 보지 않습니다. 서버 계정이 아닌 계정으로 실행될 수 있기 때문입니다.
- **`MCP_HOST=::1`은 이 장비 안에서만 받는 주소입니다.** 서버가 TLS 없이 `::1`에서 받을 때, 비밀번호가 암호화되지 않고 네트워크를 지난다는 경고를 하지 않습니다.
- **문서.** 위저드 설명이 다섯 곳에서 위저드가 하는 대로 적혔습니다. 종료 코드, 표준 배치 밖에서 비밀번호 파일이 놓이는 곳, 없어진 비밀번호 파일, 암호화되지 않은 주소로 비밀번호를 보내기 전에 묻는 때, 7단계에서 Enter가 하는 일입니다. "접속 점검"에 `--check`를 서버 실행 계정으로 돌리라고 적었습니다. `AUDIT_LOG`가 설정된 서버에서 root로 돌린 점검은 서버가 쓸 수 없는 감사 로그를 남깁니다.

## 2.1.0 (2026-12-31)

올릴 때 할 일은 없습니다. 서버와 설정 파일은 전과 같이 동작합니다.

- **설정 위저드.** `cloudera-mcp setup`이 설정을 순서대로 묻고, 답마다 클러스터에 확인한 뒤 설정 파일을 씁니다. 클러스터는 바꾸지 않습니다. 프록시 사용자 설정처럼 클러스터에 빠진 것은 클러스터 담당자에게 줄 요청서로 적습니다. 질문은 한국어와 영어로 나옵니다. [설정 위저드](docs/ko/install.md#setup)를 보세요. Kerberos를 쓰는 클러스터 한 곳에서 돌려 보았습니다. 서비스 계정의 아이디·비밀번호로 접속하는 방식(`BACKEND_AUTH=basic`), 디렉터리 로그인 확인, 로그인 서버(`CALLER_AUTH=oauth`)는 클러스터를 흉내 낸 테스트로만 돌렸습니다.
- **설정에 적힌 파일에 서버가 닿지 못할 때.** 비밀번호 파일이 없거나 읽을 수 없을 때, 그리고 keytab이나 CA 묶음이 서버 계정이 들어갈 수 없는 폴더에 있을 때, 고칠 다른 설정과 함께 알려 줍니다. 전에도 서버는 시작하지 않았지만 오류 추적(traceback)으로 끝났습니다.
- **`--check`가 긴 답의 끝을 남깁니다.** 300자를 넘는 답은 앞과 끝을 함께 보여 줍니다. 원인은 끝에 있습니다.

## 2.0.0 (2026-12-25)

### 1.1에서 올릴 때 할 일

**1. 설정 이름을 바꿉니다.** 옛 이름이 남아 있으면 서버가 시작하지 않고 새 이름을 알려 줍니다.

| 1.1 | 2.0 |
|---|---|
| `IMPALA_TIMEOUT` | `IMPALA_TIMEOUT_SECONDS` |
| `HTTP_TIMEOUT` | `HTTP_TIMEOUT_SECONDS` |
| `LDAP_TIMEOUT` | `LDAP_TIMEOUT_SECONDS` |
| `SERVICE_USER` | `BACKEND_USER` |
| `SERVICE_PASSWORD`, `SERVICE_PASSWORD_FILE` | `BACKEND_PASSWORD`, `BACKEND_PASSWORD_FILE` |
| `NOT_IN_NULL_GUARD` | `QUERY_NOT_IN_NULL_GUARD` |

**2. 결과 정책을 정책 파일로 옮깁니다.** 아래 설정 8개는 더 읽지 않습니다. 남아 있으면 서버가 시작하지 않습니다.
값은 `POLICY_FILE`이 가리키는 TOML 파일에 적습니다. [mcp/examples/policy.toml](mcp/examples/policy.toml)에서 시작하세요.

`SMALL_COUNT_USERS`, `SMALL_COUNT_MIN`, `SMALL_COUNT_SCHEMA_FILE`, `RESULT_DISPLAY_MASKS`, `RESULT_MASKED_VALUE_PATTERNS`,
`RESULT_COLUMN_MASKS`, `RESULT_COLUMN_MASK_USERS`, `OWN_CUSTOMER_USERS`

- 본인 고객 자료만 보여 주는 규칙(`OWN_CUSTOMER_USERS`)은 서버에서 빠졌습니다. 사이트 정책 코드로 씁니다.
  예시는 [mcp/examples/policies/own_customers.py](mcp/examples/policies/own_customers.py)입니다.

**3. 도구를 이름으로 부르는 클라이언트를 고칩니다.**

| 1.1 | 2.0 |
|---|---|
| `atlas_search` | `atlas_search_entities` |
| `ranger_search_access_audits`의 인자 `request_user` | `user` |
| `ranger_search_access_audits`의 날짜 `MM/DD/YYYY` | `YYYY-MM-DD` |

**4. 서버의 파일을 정해진 자리에 둡니다.** 예시 파일과 서비스 파일의 경로가 이 모양을 따릅니다.

```
/opt/cloudera-mcp-chat/
├── app/  venv/     업그레이드 때 교체
├── conf/           ca-bundle.pem, mcp/(cloudera-mcp.env, policy.toml, policies/), chat/(cloudera-chat.env 등)
├── secrets/        keytab, TLS 키, 비밀번호 파일
├── data/           웹 채팅의 대화 기록
├── log/            감사 로그
└── run/            서버 자신의 Kerberos 티켓
```

- 설정 예시의 이름과 자리가 바뀌었습니다: `mcp/deploy/cloudera-mcp.env.example`.

**5. MCP 서버의 패키지를 다시 설치합니다.** MCP 라이브러리가 1.x에서 2.x로 바뀌어 새 패키지가 들어옵니다(`mcp-types`, `httpx2` 등).
`venv`를 새로 만들고 `constraints.txt`로 설치합니다. 이 때문에 바꿀 설정은 없습니다. 파이썬은 그대로 3.11 이상입니다.

### MCP 서버: 새 기능

- **MCP 규격 2026-07-28**: 연결 절차와 세션 없이 요청마다 답하는 새 규격을 받습니다. 그 이전 규격(2025-11-25까지)의
  클라이언트도 같은 주소에서 전처럼 받습니다. 설정은 없습니다. Claude Code 2.1.352가 새 규격으로 붙는 것을 확인했습니다.
- **로그인 서버(OAuth) 인증** `CALLER_AUTH=oauth`: 회사 로그인 서버(OAuth 2.1, OpenID Connect)가 발급한 토큰을 받습니다.
  클라이언트는 서버 주소만 알면 로그인 서버를 찾아 로그인합니다. 이 서버용으로 발급된 토큰만 받고(`aud` 확인),
  토큰의 사용자를 클러스터 사용자로 바꿉니다(`OAUTH_USER_DOMAINS`, `OAUTH_USER_MAP_FILE`). 설정은 `OAUTH_*` 9개입니다.
  로그인 서버 자체는 들어 있지 않습니다. 실제 로그인 서버 제품과 Claude Desktop, claude.ai 커넥터에는 아직 붙여 보지 않았습니다.
- **Semantic Search(OpenSearch)** 읽기 도구 4개: `semantic_search_list_indices`, `semantic_search_describe_index`,
  `semantic_search_query_documents`, `semantic_search_count_documents`. Knox를 거쳐 사용자 본인 권한으로 읽습니다.
- **Impala**: `impala_get_table_details`(파티션, 형식, 통계, Iceberg 이력), `impala_explain_query`(실행 계획).
  코디네이터가 여럿이면 응답하는 곳으로 넘어갑니다. 실행 시간 제한을 Impala에도 전달합니다.
- **Ranger**: `ranger_get_user_roles`, `ranger_search_changes`(누가 정책을 바꿨는지). 정책 검색과 접근 감사 검색에 조건을 더했습니다.
- **Atlas**: `atlas_get_entity_audit`, `atlas_get_glossary_term`. 엔티티와 리니지를 테이블 이름으로 조회할 수 있습니다.
- **결과 정책**: 정책 파일 하나에 적고, 사이트가 직접 쓴 정책 코드를 끼울 수 있습니다.
- **안내와 거절에 코드**: 결과의 `notices`에 `{code, text}`가, 거절은 `refused[코드]: 문장`으로 끝납니다. 포함된 정책의 문장은 정책 파일에서 바꿀 수 있습니다.
- **감사 로그**: 도구 호출과 거절된 로그인을 한 줄씩 남깁니다(`AUDIT_LOG`). 결과는 적지 않습니다.
- **보호 한도**: 사용자별 호출 한도(`RATE_LIMIT_PER_MINUTE`), 틀린 비밀번호 한도(`AUTH_FAILURE_LIMIT`), 응답할 호스트 제한(`MCP_ALLOWED_HOSTS`).
- **상태 확인 주소** `/healthz`, `/readyz`와 **접속 점검** `--check`, `--check-user`.
- **사용자 계정으로 확인**: `mcp/examples/check_as_user.py`. 실행 중인 서버를 한 사람의 계정으로 불러 로그인, 서비스별 도구, 브리지를 확인합니다.
- **도구 끄기**: `DISABLED_TOOLS`에 이름이나 패턴(`ranger_*`)으로 적습니다.
- 모든 도구에 읽기 전용 표시와 제목이 붙습니다.
- **도구 명세**: 도구마다의 인자와 그 설명, 결과 항목, 호출 예시, 안내와 거절 코드를 적은 문서가 생겼습니다([한국어](docs/ko/tools.md), [English](docs/en/tools.md)). 코드에서 만들어 내며(`mcp/docgen/tools.py`), 코드와 어긋나면 테스트가 실패합니다.
- **문서**: MCP 서버 문서를 주제별 페이지로 나눴습니다. 영문(`docs/en/`)과 한국어(`docs/ko/`)로 있습니다: 설치와 실행, 인증, 클라이언트 연결, 설정, Semantic Search, 결과 정책, 운영.
  한 파일이던 `mcp/README.md`의 글을 옮긴 것이고, 내용은 같습니다. 맨 위의 문서(`README`, `CHANGELOG`, `SECURITY`, `CONTRIBUTING`)는 영문이고 한국어는 `*.ko.md`입니다.
- **라이선스**: Apache License 2.0으로 제공합니다(`LICENSE`, `NOTICE`). 설치 패키지에도 함께 들어갑니다.
  소스에서 직접 빌드할 때는 setuptools 77 이상이 필요합니다(pip가 알아서 받습니다).
- **오프라인 설치 묶음**: `mcp/deploy/make-bundle.sh`가 저장소와 한 종류의 서버에 맞는 Python 패키지를 파일 하나로 만들고, `mcp/deploy/install-bundle.sh`가 네트워크 없이 그것으로 설치합니다. [인터넷이 안 되는 서버에 설치](docs/ko/install.md#offline)를 보세요.

### MCP 서버: 고친 것

- `WITH ... INSERT`처럼 조회로 시작하는 쓰기 문장이 읽기 전용 검사를 통과하던 것
- 문자열 안의 `--`, `/* */`가 주석으로 잘려 조회문이 달라지던 것
- 실행 시간 초과가 결과를 가져오는 중에 나면 `query.timeout`으로 알리지 못하던 것
- 설정 파일에서 값 뒤에 붙은 주석(`값   # 설명`)이 값의 일부로 읽히던 것. 예시 파일을 그대로 쓰면 서버가 뜨지 않았습니다
- LDAP 확인이 다른 요청을 붙잡아 두던 것
- 로그인 서버 안내 문서(`/.well-known/oauth-protected-resource`)가 Knox 토큰 주소를 로그인 서버로 알려 주던 것.
  Knox 토큰 주소는 OAuth 로그인 서버가 아닙니다. 이제 `authorization_servers`에는 `OAUTH_ISSUER`만 들어가고,
  Knox 토큰 주소는 `knox_token_url` 항목으로 따로 나옵니다. 401 응답이 가리키는 안내 문서 주소는 `.../oauth-protected-resource/mcp`입니다

### MCP 서버: 달라진 동작

- 도구 결과의 JSON 글이 들여쓰기 없이 한 줄로 나옵니다. 내용은 같습니다. 거절과 오류의 문장은 그대로입니다.
- 클라이언트에게 주는 도구 설명에서 소스의 들여쓰기 공백을 뺐습니다. 글은 같습니다.
- 서버가 클라이언트에게 알리는 버전이 이 서버의 버전입니다(전에는 MCP 라이브러리의 버전).
- 브리지(`cloudera-mcp-bridge`)가 호출마다 요청을 한 번 보냅니다(전에는 세 번). 원격 서버가 옛 버전이면 전처럼 묻습니다.
  서버가 자격증명을 거절하면 `HTTP 401` 같은 상태를 그대로 알려 줍니다.

### MCP 서버: 안쪽 구조

- MCP 라이브러리를 2.x로 올렸습니다(`mcp>=2.4,<3`). `constraints.txt`의 해당 버전으로 서버(Python 3.11, RHEL 8)에 설치해
  테스트와 실제 클러스터 호출을 확인했습니다(2026-12-25).
- 코드를 `auth/`, `clients/`, `sql/`, `policies/`, `tools/`로 나눴습니다. 동작은 같습니다.
- Ranger와 Atlas로 가는 연결을 호출 사이에 유지합니다. 쿠키는 두지 않습니다. 두 서비스는 세션 쿠키가 있는 요청을
  그 세션을 연 사용자로 실행하므로, 쿠키가 남으면 뒤 사용자의 요청이 앞 사용자 권한으로 실행됩니다.
- 사이트 정책 코드는 `cloudera_mcp.policies`에서만 가져다 씁니다.
- 이름 규칙을 테스트(`mcp/tests/test_naming.py`)로 지킵니다.

## 1.1.0 (2026-12-19)

첫 버전입니다.
