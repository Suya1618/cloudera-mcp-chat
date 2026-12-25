# Semantic Search

[문서 안내](README.md) | [English](../en/semantic-search.md)

Cloudera Semantic Search(OpenSearch)는 사용자를 대리할 수 있는 계정이 Knox 하나뿐이고, 다른 계정을 등록하는 설정이 없습니다.
그래서 이 서비스만 Knox를 거치고, 사용자가 이 서버에 보낸 자격증명을 그대로 Knox에 전달합니다.

```
MCP 클라이언트 ──(아이디·비밀번호 또는 Knox 토큰)──▶ cloudera-mcp ──(같은 자격증명)──▶ Knox ──(사용자 지정)──▶ Semantic Search
```

| 호출자 인증 | 설정 | 주소 예 |
|---|---|---|
| `ldap` (아이디·비밀번호) | `SEMANTIC_SEARCH_URL` | `https://<knox-host>:8443/gateway/cdp-proxy-api/opensearch` |
| `knox` (Knox 토큰) | `SEMANTIC_SEARCH_TOKEN_URL` | `https://<knox-host>:8443/gateway/cdp-proxy-token/opensearch` |

- 두 설정이 모두 비어 있으면 Semantic Search 도구는 등록되지 않습니다.
- 자격증명은 요청 하나를 처리하는 동안만 들고 있고, 위 주소로만 보냅니다. 저장하거나 로그에 남기지 않습니다. 주소는 `https`여야 합니다.
- 주소가 설정되지 않은 서버는 자격증명을 도구 쪽으로 넘기지 않습니다.
- `CALLER_AUTH=none`에서는 쓸 수 없습니다. 전달할 자격증명이 없습니다. 주소는 적었는데 그에 맞는 호출자 인증(`SEMANTIC_SEARCH_URL`에는 `ldap`, `SEMANTIC_SEARCH_TOKEN_URL`에는 `knox`)이 켜져 있지 않으면 서버는 시작하지 않습니다.
- `CALLER_AUTH=oauth`로 들어온 사용자도 쓸 수 없습니다. 로그인 서버 토큰은 이 서버용이라 Knox로 넘기지 않습니다.
- **MCP 보안 지침과 다른 점**: MCP 보안 지침은 서버가 받은 자격증명을 다른 서비스로 그대로 넘기지 말라고 권합니다. 이 서버는 Semantic Search에서만 그렇게 합니다. Semantic Search가 사용자를 대리하는 계정으로 Knox만 받기 때문입니다. 대신 보내는 곳을 그 자격증명 종류에 설정한 Knox 주소로 묶고, 다른 주소로 넘기는 응답(리다이렉트)은 따르지 않습니다. 이 방식을 받아들일 수 없는 곳에서는 두 주소를 비워 두면 됩니다. Impala·Ranger·Atlas는 자격증명을 넘기지 않습니다.
- Knox 토큰은 `SEMANTIC_SEARCH_TOKEN_URL`의 토폴로지가 받아 주는 토큰이어야 합니다. 기준은 그 토폴로지의 `JWTProvider` 설정입니다.
  시험 클러스터에서는 `knox.token.exp.server-managed=true`, `knox.token.audiences=cdp-proxy-token`이었습니다.
  Kerberos 티켓으로 토큰을 주는 토폴로지는 `knox.token.exp.server-managed=false`이고 토큰에 대상(audience)이 없었습니다.
  그 토큰은 이 서버의 로그인에는 쓰였지만, Semantic Search에서는 Knox가 `HTTP 401: Unknown token`으로 거절했습니다(2026-12-25).
  브리지의 Kerberos 방식으로 들어온 호출자가 Semantic Search까지 쓰려면 두 토폴로지의 이 설정이 맞아야 합니다.
  Knox 토큰 화면에서 만든 토큰은 `knox.token.exp.server-managed=true`, 대상 `cdp-proxy-token`이었고,
  그 토큰으로는 로그인과 Semantic Search 도구 4개가 모두 동작했습니다(2026-12-25).

## 클러스터 준비

1. Cloudera Manager의 Semantic Search 설정에서 **Enable Kerberos Authentication**을 켜고 Semantic Search를 재시작합니다.
   켜야 Knox가 사용자를 대리하도록 등록됩니다.
2. 위 Knox 토폴로지에 `OPENSEARCH` 서비스가 있는지 확인합니다.
3. Ranger의 OpenSearch 서비스에서 사용자별로 인덱스 권한을 줍니다.
4. 브라우저에서 `<SEMANTIC_SEARCH_URL>/_plugins/_security/authinfo`를 열어 본인 아이디로 로그인합니다.
   `user_name`이 본인 아이디로 나오면 준비가 된 것입니다.

## 알아 둘 점

- 인덱스 이름과 문서 수는 읽을 권한이 없는 인덱스도 목록에 나올 수 있습니다. 문서 내용은 Ranger가 허용한 것만 나옵니다.
- **문서 단위 보안**을 쓰는 클러스터에서는 검색과 문서 수(`semantic_search_count_documents`)가 사용자에게 허용된 문서만 셉니다.
  허용된 문서가 없으면 오류가 아니라 0건이 나옵니다. 인덱스 목록의 `documents`는 그와 무관하게 인덱스 전체 수입니다.
  `admin` 계정은 이 제한을 받지 않으므로, 동작 확인은 `admin`이 아닌 계정으로도 해야 합니다.
  시험 클러스터(CDP 7.3.3, Semantic Search 파셀 3.6.0_7.3.2, 기술 미리보기)에서는 문서의 `ranger_role` 필드와 사용자의 Ranger 역할을 비교했습니다(2026-12-25 확인).
- 인덱스 목록에서 OpenSearch의 보안 감사 로그(`security-auditlog-날짜`, 하루에 하나씩 생김)는 뺍니다. 뺀 개수는 결과의 `hidden`에 나옵니다.
  뺄 이름은 `SEMANTIC_SEARCH_HIDDEN_INDICES`로 바꿉니다(`*` 사용 가능, 비우면 빼지 않음). 목록을 짧게 하는 기능이고 접근을 막는 기능이 아닙니다.
  이름을 정확히 적어 부르면 그대로 조회되며, 누가 읽을 수 있는지는 Ranger가 정합니다.
  이름이 `.`로 시작하는 인덱스(OpenSearch가 스스로 쓰는 것)는 언제나 빼고, `hidden`에 세지 않습니다. `semantic_search_describe_index`도 `*`로 물으면 같은 인덱스를 뺍니다.
- 의미 검색(`neural`)은 임베딩 모델이 등록되어 있어야 하고, 사용자에게 모델 실행 권한(OpenSearch 역할)이 있어야 합니다.
- 혼합 검색(`hybrid`)은 인덱스의 기본 검색 파이프라인(`index.search.default_pipeline`)이 설정되어 있어야 합니다.
- 도구는 주소 뒤에 `?`로 붙는 값을 쓰지 않고, 검색과 건수는 POST로 보냅니다. Knox가 GET 요청의 본문을 전달하지 않기 때문입니다.
- 검색 결과에서 임베딩 벡터는 뺍니다. 숫자만 17개 이상 이어진 목록을 벡터로 봅니다.
