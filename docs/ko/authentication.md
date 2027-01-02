# 인증

[문서 안내](README.md) | [English](../en/authentication.md)

서버는 두 가지를 따로 정합니다. 호출자 인증은 요청한 사람이 누구인지 확인하는 방식이고, 클러스터 인증은 서버 자신이 클러스터에 접속하는 방식입니다.

## 인증 옵션

| 구분 | 설정 | 값 | 동작 |
|---|---|---|---|
| 호출자 인증 | `CALLER_AUTH` | `knox` | `Authorization: Bearer <Knox JWT>`를 Knox JWKS로 검증하고 `sub`를 사용자로 씁니다 |
| | | `ldap` | `Authorization: Basic`의 아이디·비밀번호로 LDAP에 bind해 확인합니다 |
| | | `oauth` | `Authorization: Bearer <로그인 서버 토큰>`을 그 서버의 서명 키로 검증합니다. [로그인 서버 (OAuth)](#oauth)를 보세요 |
| | | `knox,ldap` | 쉼표로 여러 개를 적으면 모두 받습니다 |
| | | `none` | 모든 요청을 `DEV_USER`로 실행합니다. 개발용입니다 |
| 클러스터 인증 | `BACKEND_AUTH` | `kerberos` | 프록시 계정 keytab으로 접속합니다 (Kerberos 클러스터) |
| | | `basic` | 서비스 계정 아이디·비밀번호로 접속합니다 (Kerberos 없는 클러스터) |

- 전체 설정은 [mcp/deploy/cloudera-mcp.env.example](../../mcp/deploy/cloudera-mcp.env.example)에 있습니다. 서버가 읽는 설정이 모두 적혀 있습니다.
- 로그인 실패 한도와 Knox 토큰 확인에 쓰는 설정은 [설정의 보호 한도](configuration.md#limits)에 있습니다.
- Semantic Search만 사용자가 보낸 자격증명을 Knox로 전달합니다. [Semantic Search](semantic-search.md)를 보세요.
- 클라이언트에서 자격증명을 넣는 법은 [클라이언트 연결](clients.md)에 있습니다.
- 적지 않으면 `CALLER_AUTH`는 `knox`, `BACKEND_AUTH`는 `kerberos`입니다. 방식별 설정(`KNOX_*`, `LDAP_*`, `KRB_*`, `BACKEND_*`)은 [그 밖의 설정](configuration.md#other)에서 설명합니다.
- `ALLOWED_USERS`를 적으면, 거기 없는 사용자는 로그인한 뒤 HTTP 403을 받습니다.
- `BACKEND_AUTH=basic`은 Kerberos를 쓰는 클러스터 한 곳에서 돌려 보았습니다. Impala, Ranger, Atlas가 서비스 계정의 비밀번호를 받았습니다. 사용자 대리는 거절되는 것만 확인했습니다. 그 계정에 프록시 사용자 설정이 없었기 때문입니다. 비밀번호로 접속한 계정의 사용자 대리를 Ranger와 Atlas가 받아 주는지는 확인하지 못했습니다. 쓰는 클러스터에서 `--check-user`로 확인하세요.

<a id="oauth"></a>

## 로그인 서버 (OAuth)

`CALLER_AUTH=oauth`는 회사의 로그인 서버(OAuth 2.1, OpenID Connect)가 발급한 토큰을 받습니다.
Claude처럼 OAuth로 로그인하는 MCP 클라이언트는 서버 주소만 등록하면 됩니다. 클라이언트가 로그인 창을 띄우고, 사용자마다 자기 계정으로 들어옵니다.

```
① 클라이언트 ──(토큰 없이 호출)──▶ cloudera-mcp        401 + 안내 문서 주소
② 클라이언트 ──(안내 문서 읽기)──▶ cloudera-mcp        로그인 서버 주소(OAUTH_ISSUER)
③ 사용자     ──(브라우저 로그인)──▶ 로그인 서버         이 서버용 토큰 발급
④ 클라이언트 ──(Bearer 토큰)────▶ cloudera-mcp        서명·발급자·대상·만료 확인 → 클러스터 사용자로 실행
```

이 서버는 로그인을 직접 받지 않습니다. 로그인 서버가 어디인지 알려 주고(①②), 그 서버가 준 토큰을 검증합니다(④).
로그인 서버는 이 제품에 들어 있지 않습니다. Microsoft Entra ID, Okta, Keycloak처럼 이미 쓰는 것을 연결합니다.

| 설정 | 기본값 | 뜻 |
|---|---|---|
| `OAUTH_ISSUER` | (필수) | 로그인 서버의 발급자 주소. 로그인 서버가 적는 글자 그대로 적습니다(끝의 `/`까지). 토큰의 `iss`와 같아야 하고, `https` 주소여야 합니다(`http`는 `localhost`에만) |
| `MCP_PUBLIC_URL` | (필수) | 클라이언트가 보는 이 서버의 주소. 안내 문서와 토큰 대상 확인에 씁니다 |
| `OAUTH_AUDIENCE` | `MCP_PUBLIC_URL` + `/mcp` | 토큰의 `aud`에 있어야 하는 값. 로그인 서버가 다른 값을 넣으면 그 값을 적습니다. 쉼표로 여러 값을 적을 수 있고, 토큰에는 그중 하나가 있으면 됩니다 |
| `OAUTH_JWKS_URL`, `OAUTH_JWKS_FILE` | 없음 | 서명 키의 주소나 파일. 비워 두면 발급자 주소에서 찾습니다 |
| `OAUTH_USER_CLAIM` | `preferred_username` | 토큰에서 사용자를 알려 주는 항목 |
| `OAUTH_USER_DOMAINS` | 없음 | 여기 적힌 도메인의 주소는 `@` 앞부분을 소문자로 바꿔 클러스터 사용자로 씁니다 |
| `OAUTH_USER_MAP_FILE` | 없음 | 규칙으로 안 되는 사람을 적는 표 (TOML) |
| `OAUTH_SCOPES` | 없음 | 클라이언트에게 알려 줄 범위(scope) 이름. 서버는 토큰의 범위를 검사하지 않습니다 |
| `OAUTH_LEEWAY_SECONDS` | 30 | 토큰 만료를 볼 때 허용하는 시계 차이 |

**토큰을 받는 조건.** 하나라도 어긋나면 401입니다.

- 로그인 서버가 공개한 키로 서명되어 있습니다 (RS·PS·ES 계열만 받습니다).
- `iss`가 `OAUTH_ISSUER`와 같습니다.
- `aud`에 이 서버가 있습니다. **같은 로그인 서버가 다른 서비스용으로 준 토큰은 받지 않습니다.** 이 확인은 끌 수 없습니다.
- 만료되지 않았습니다.

**토큰의 사용자를 클러스터 사용자로 바꾸는 순서.**

1. `OAUTH_USER_MAP_FILE`에 있으면 거기 적힌 이름
2. `OAUTH_USER_DOMAINS`에 있는 도메인의 주소면 `@` 앞부분 (`Kim@example.com` → `kim`)
3. 그 밖에는 값 그대로

결과가 사용자 이름 모양이 아니면 거절합니다. 적지 않은 도메인의 주소는 추측하지 않고 거절합니다.

```toml
# conf/mcp/oauth-users.toml: 파일을 바꾸면 재시작 없이 다시 읽습니다
[users]
"kim.minsu@example.com" = "mskim"
"0b7e-opaque-id" = "analyst"
```

**알아 둘 것**

- Semantic Search는 `oauth`로 들어온 사용자에게 열리지 않습니다. 이 토큰은 이 서버용이라 Knox로 넘기지 않습니다.
- `ALLOWED_USERS`, 호출 한도, 감사 로그는 바뀐 뒤의 클러스터 사용자 이름으로 적용됩니다.
- `knox`와 함께 켜면 토큰의 발급자를 보고 어느 쪽으로 검증할지 정합니다.
- 서버가 로그인 서버의 서명 키를 찾지 못하면 토큰을 받지 않고, 30초 뒤에 다시 찾습니다. 이미 받아 둔 키는 몇 분 동안 쓰므로, 로그인 서버가 사라진 것은 그만큼 늦게 드러납니다. 닿지 않는 망이면 `OAUTH_JWKS_FILE`을 씁니다.
- OAuth는 사용자 확인만 풉니다. 클라이언트가 이 서버 주소에 닿는 길(망 연결)은 따로 열어야 합니다.

**시험한 범위.**

- MCP 공식 SDK의 클라이언트가 주소만 받아 ①~④를 끝내고 도구를 부르는 것을 테스트로 확인합니다(`mcp/tests/test_oauth_flow.py`).
- Claude Code 2.1.352를 직접 붙여 보았습니다(2026-12-25, MCP 규격 2026-07-28로 연결). 로그인 서버는 테스트용이고, 클러스터 자리에는 테스트용 대역을 두었습니다.

| 경우 | 결과 |
|---|---|
| 주소만 등록하고 로그인 | 클라이언트 자동 등록, PKCE, 이 서버 주소를 대상(`resource`)으로 한 토큰으로 도구 호출 |
| 로그인 서버가 자동 등록을 받지 않음 | 미리 만든 클라이언트 ID로 등록하면 로그인과 도구 호출이 됨. ID 없이 등록하면 Claude Code가 방법을 안내함 |
| 토큰 만료, 갱신 토큰 있음 | Claude Code가 다시 로그인하지 않고 새 토큰을 받아 계속 연결 |
| 토큰 만료, 갱신 토큰 없음 | Claude Code가 "로그인 필요"로 표시. 다시 로그인하면 연결 |

- 로그인한 사용자로 실제 클러스터의 도구를 부르는 것을 확인했습니다(2026-12-25, 로그인 서버는 테스트용).
  `OAUTH_USER_DOMAINS`로 바꾼 이름이 클러스터 사용자가 되고, Impala와 Ranger의 결과가 사용자마다 달랐습니다.
  다른 서비스용 토큰, 대상이 없는 토큰, 다른 도메인의 사용자, 만료된 토큰은 401로 거절했습니다.
- 실제 로그인 서버 제품(Entra ID, Okta, Keycloak)과 Claude Desktop, claude.ai 커넥터에는 아직 붙여 보지 않았습니다.

**Entra ID 설정 예** (Anthropic 문서 기준, 시험하지 않음)

```
OAUTH_ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0
OAUTH_AUDIENCE=<API 앱의 client ID>        # v2 토큰은 aud에 앱 ID가 들어갑니다
OAUTH_USER_CLAIM=preferred_username
OAUTH_USER_DOMAINS=<회사 도메인>
```
