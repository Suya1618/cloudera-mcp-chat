# cloudera-mcp

[English](README.md) | 한국어

여러 사용자가 함께 쓰는 Cloudera용 MCP 서버입니다. Impala, Ranger, Atlas, Semantic Search 도구를 제공하고,
모든 호출을 **요청한 사용자 본인 권한**으로 실행합니다. 허용 여부는 Ranger가 사용자별로 판단합니다. 도구는 모두 읽기 전용입니다.

```
MCP 클라이언트 ──(Knox 토큰, LDAP 아이디·비밀번호, 또는 로그인 서버 토큰)──▶ cloudera-mcp ──(프록시 계정 + doAs=사용자)──▶ Impala / Ranger / Atlas
```

- Impala, Ranger, Atlas에는 사용자 자격증명을 넘기지 않습니다. 사용자를 확인한 뒤 프록시 계정으로 접속하고 `doAs`로 사용자를 지정합니다.
- Semantic Search만 방식이 다릅니다. 사용자가 보낸 자격증명을 Knox로 전달합니다. [Semantic Search](../docs/ko/semantic-search.md)를 보세요.
- 인증에 실패한 요청은 도구가 실행되기 전에 401로 끝납니다.

## 문서

설치부터 운영까지의 문서는 [docs/ko/](../docs/ko/README.md)에 있습니다.

[설치와 실행](../docs/ko/install.md) ·
[인증](../docs/ko/authentication.md) ·
[클라이언트 연결](../docs/ko/clients.md) ·
[설정](../docs/ko/configuration.md) ·
[Semantic Search](../docs/ko/semantic-search.md) ·
[결과 정책](../docs/ko/policies.md) ·
[운영](../docs/ko/operations.md) ·
[도구 명세](../docs/ko/tools.md)

이 파일에는 도구 요약과, 코드를 고치는 사람이 볼 것(이름 규칙, 개발)이 있습니다.

## 도구

도구마다의 인자, 결과 항목, 안내와 거절 코드는 **도구 명세**에 있습니다: [한국어](../docs/ko/tools.md), [English](../docs/en/tools.md).
도구 명세는 코드에서 만들어 내므로 직접 고치지 않습니다(아래 "개발" 참고). 아래 표는 한눈에 보는 요약입니다.

| 도구 | 설명 |
|---|---|
| `whoami` | 현재 사용자와 사용 가능한 서비스 |
| `impala_list_databases`, `impala_list_tables`, `impala_describe_table` | 사용자에게 보이는 데이터베이스, 테이블, 컬럼 |
| `impala_get_table_details` | 테이블 상세: 파티션 컬럼, 형식, Iceberg 여부, 행 수와 크기, 속성. 선택: 컬럼 통계, 파티션 목록, Iceberg 스냅샷 이력 |
| `impala_execute_query` | 읽기 전용 SQL 한 문장 실행. 행 수는 `QUERY_MAX_LIMIT`로 제한 |
| `impala_explain_query` | 조회문을 실행하지 않고 실행 계획만 반환. 잘못된 컬럼·테이블 이름을 실행 전에 확인 |
| `ranger_list_services` | Ranger 서비스 목록 |
| `ranger_search_policies`, `ranger_get_policy` | 정책 검색(서비스 하나 또는 전체, 사용자·그룹·종류·태그로 좁히기, 전체 건수와 쪽 넘김)과 정책 전문 |
| `ranger_get_user_roles` | 사용자가 가진 Ranger 역할 (기본은 본인) |
| `ranger_search_access_audits` | 접근 감사 로그 조회: 누가 무엇에 접근했고 허용·거부됐는지 (Ranger 감사 권한 필요) |
| `ranger_search_changes` | Ranger 변경 이력: 누가 언제 정책을 만들고 고쳤는지, 항목별 이전 값과 새 값 (관리자·감사자 권한 필요) |
| `atlas_get_ontology` | 데이터베이스의 테이블·컬럼 설명과 업무 용어집(개념, 지표, 규칙, 기간 표현)을 한 문서로 반환. NL2SQL 전에 먼저 호출 |
| `atlas_search_entities`, `atlas_get_entity`, `atlas_get_lineage` | 카탈로그 검색, 엔티티, 리니지. 엔티티와 리니지는 테이블 이름만으로 조회 가능 |
| `atlas_get_entity_audit` | 엔티티 변경 이력: 누가 언제 태그를 붙이고 속성을 고쳤는지 |
| `atlas_list_classifications`, `atlas_list_glossaries`, `atlas_list_glossary_terms` | 분류와 용어집 |
| `atlas_get_glossary_term` | 용어 하나의 정의 전문, 관련 용어, 연결된 테이블·컬럼 |
| `semantic_search_list_indices`, `semantic_search_describe_index` | Semantic Search 인덱스 목록과 필드(벡터 필드 표시) |
| `semantic_search_query_documents` | OpenSearch 질의로 문서 검색(키워드 `match`, 의미 `neural`, 혼합 `hybrid`). 건수는 `SEMANTIC_SEARCH_MAX_HITS`로 제한 |
| `semantic_search_count_documents` | 질의에 맞는 문서 수 |

## 이름 규칙과 약속

새 설정, 도구, 문구를 더할 때 아래 규칙을 따릅니다. `tests/test_naming.py`가 지키는지 확인합니다.

| 무엇 | 규칙 | 예 |
|---|---|---|
| 서비스 이름 | `impala`, `ranger`, `atlas`, `semantic_search`. 설정, 도구, 파일에 같은 이름을 씁니다 (Ranger와 Atlas는 클라이언트 파일 하나 `clients/rest.py`를 같이 씁니다) | `IMPALA_HOSTS`, `impala_list_tables`, `clients/impala.py` |
| 설정 | `대상_속성`. 시간은 `_SECONDS`로 끝납니다 | `LDAP_TIMEOUT_SECONDS` |
| 도구 | `서비스_동사_대상`. 동사는 `list`, `get`, `search`, `describe`, `execute`, `explain`, `query`, `count` 가운데 하나입니다 (`whoami`만 다르게 지었습니다). 인자는 `limit`, `offset`, `database`, `table`, `user`, 날짜는 `YYYY-MM-DD` | `ranger_search_policies` |
| 안내·거절 코드 | `영역.내용`. 영역은 `query`, `server`, 또는 정책 이름 | `small_count.suppressed` |

아래는 쓰는 쪽과 맺은 **약속**입니다. 바꾸면 버전의 앞자리를 올리고 [CHANGELOG](../CHANGELOG.ko.md)에 올릴 때 할 일을 적습니다.

- 설정 이름과 뜻
- 도구 이름, 인자, 결과 항목
- 안내·거절 코드
- 정책 파일의 형식, 사이트 정책 코드가 쓰는 `cloudera_mcp.policies`
- 감사 로그의 항목
- 실행 명령과 옵션(`cloudera-mcp`, `cloudera-mcp-bridge`, `--env-file`, `--check`, `--check-user`, `cloudera-mcp setup`, `--lang`)
- 서버 폴더 구조(`conf`, `secrets`, `log`, `run`)

버전 번호는 MCP와 웹 채팅이 함께 씁니다. 새 기능은 가운데 자리, 고침은 끝자리를 올립니다.

## 개발

```bash
# 상위 폴더에서 한 번: python3 -m venv .venv && .venv/bin/pip install -e 'mcp[dev]'
cd mcp && ../.venv/bin/python -m pytest
```

코드는 `src/cloudera_mcp/` 아래에 이렇게 나뉘어 있습니다.

```
server.py  settings.py  messages.py  errors.py     시작점, 설정, 사용자 문구, 오류 종류
audit.py  diagnose.py  bridge.py  ontology.py      감사 로그, 접속 점검, stdio 브리지, 온톨로지 문서
auth/        로그인(caller, knox, ldap, oauth, 서명 키 keys, context)과 서버 자신의 클러스터 로그인(backend)
clients/     서비스 접속: impala, rest(Ranger·Atlas), semantic_search
sql/         조회문 확인(guard), NOT IN 보정(not_in)
policies/    결과 정책: base, small_count, masks
tools/       도구: toolbox, impala, ranger, atlas, semantic_search
wizard/      `cloudera-mcp setup`: 질문(flow), 문장(texts), 설정 파일(envfile), 클러스터 확인(cluster)
```

서비스를 하나 더할 때는 `clients/`와 `tools/`에 그 서비스 이름의 파일을 하나씩 만들고, `settings.py`에 설정을,
`server.py`, `tools/__init__.py`, `diagnose.py`에 등록을 더합니다. 설정은 예시 파일에도 적고, 설정 위저드가 묻게 합니다(`wizard/flow.py`).
서비스 이름을 적어 둔 목록이 세 곳 더 있습니다. `docgen/tools.py`의 `SERVICES`, `examples/check_as_user.py`의 `SERVICES`, `tests/test_naming.py`의 서비스 파일 목록입니다.

### 도구 명세 만들기

도구 명세(`docs/en/tools.md`, `docs/ko/tools.md`)는 코드에서 만들어 냅니다. 도구를 더하거나 고친 뒤에 돌립니다.

```bash
../.venv/bin/python docgen/tools.py            # 두 페이지를 다시 씀
../.venv/bin/python docgen/tools.py --check    # 쓰지 않고, 코드와 다르면 1로 끝남
```

| 명세에 나오는 것 | 가져오는 곳 |
|---|---|
| 도구 이름, 인자와 기본값 | 도구 함수의 이름과 인자 |
| 인자 설명 | 도구 등록 줄의 `arguments`. 문서에만 나오고 클라이언트에는 보내지 않음 |
| 영문 설명 | 함수 위의 설명글(docstring). AI 클라이언트가 읽는 글과 같은 글 |
| 결과 항목 | 도구 등록 줄의 `returns`. 클라이언트에는 보내지 않음 |
| 예시 (인자와 결과) | 도구의 코드를 가상의 클러스터 `docgen/example_cluster.py`에 돌려서 나온 결과 |
| 안내와 거절 코드, 문장 | `messages.py` |
| 한국어 문장 | `docgen/tools.ko.toml` |

- 인자마다 설명이 있어야 합니다. 하나라도 빠지면 도구를 등록할 때 멈추고 어느 도구인지 알려 줍니다.
- 도구, 인자, 결과 항목마다 `docgen/tools.ko.toml`에 한국어 문장이 있어야 합니다. `[tools.<name>]`에 `summary`를, 이어서 `[tools.<name>.arguments]`와 `[tools.<name>.returns]`를 적습니다. 빠진 것은 스크립트가 알려 줍니다. 한국어를 쓰지 않는다면 영어 문장을 넣고 풀 리퀘스트에 그렇게 적어 주세요.
- 이 파일의 "도구" 표는 손으로 관리합니다. 새 도구의 줄을 거기에 더합니다.
- 도구마다 예시가 있어야 합니다. `docgen/example_cluster.py`의 `CALLS`에 호출 인자를 적고, 그 도구가 클러스터에 묻는 것의 답을
  같은 파일에 적습니다. 결과는 적지 않습니다. 스크립트가 도구를 돌려서 얻습니다. 그래서 도구의 결과가 바뀌면 예시도 함께 바뀝니다.
- 테스트가 지키는 것: 두 페이지가 코드와 같은지, 한국어 문장이 도구·인자·결과 항목·코드마다 있는지,
  그리고 어느 테스트에서든 도구가 `returns`에 없는 항목을 돌려주면 그 테스트가 실패합니다.
- 함수 위 설명글은 AI가 대화마다 읽습니다. 길게 쓰면 그만큼 AI의 입력이 늘어나므로 도구를 고르고 쓰는 데 필요한 만큼만 씁니다.
  인자 설명(`arguments`)과 결과 항목(`returns`)은 문서에만 나오고 AI에게 가지 않습니다. 고쳐도 서버의 동작은 달라지지 않습니다.

## 라이선스

[Apache License 2.0](LICENSE)입니다. 저작권 표시는 [NOTICE](NOTICE)에 있습니다. 이 프로그램은 Cloudera의 공식 제품이 아닙니다.
이 폴더의 `LICENSE`는 저장소 맨 위에 있는 것과 같은 파일이고, 설치 패키지에 함께 들어갑니다.

## 웹 채팅

웹 채팅은 별도 프로그램입니다. 이 서버에 주소로 접속하며 따로 설치합니다. 아직 공개 전입니다.
