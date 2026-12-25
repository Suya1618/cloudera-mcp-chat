# 운영

[문서 안내](README.md) | [English](../en/operations.md)

## 상태 확인 주소

자격 증명 없이 응답합니다. 부하 분산 장비나 감시 도구가 씁니다.

| 주소 | 뜻 |
|---|---|
| `/healthz` | 서버가 떠 있습니다. 버전, 인증 방식, 도구 수를 알려 줍니다 |
| `/readyz` | 클러스터에 접속할 서버 자신의 신원(Kerberos 티켓)이 있습니다. 없으면 503입니다 |
| `/.well-known/oauth-protected-resource/mcp` | 클라이언트가 로그인 서버를 찾을 때 읽는 안내 문서입니다. `/mcp`를 뺀 주소로도 응답합니다 |

## 감사 로그

도구 호출과 거절된 로그인을 한 줄에 하나씩 JSON으로 남깁니다. 누가, 어떤 도구를, 어떻게 끝났는지, 얼마나 걸렸는지를 적습니다.
**도구가 돌려준 결과(조회된 자료)는 적지 않습니다.**

```json
{"time": "2026-12-24T03:25:44.316Z", "event": "tool_call", "user": "analyst", "client": "10.0.0.15", "tool": "impala_execute_query",
 "outcome": "refused", "code": "query.read_only", "duration_ms": 4, "statement_sha256": "885dc60831b23fb5",
 "arguments": {"query": "..."}, "error": "refused[query.read_only]: ..."}
```

| 항목 | 뜻 |
|---|---|
| `time`, `user`, `client` | 시각(UTC), 클러스터 사용자, 요청이 온 네트워크 주소 |
| `event` | `tool_call`(도구 호출) 또는 `auth_rejected`(로그인 거절) |
| `tool`, `duration_ms` | 부른 도구와 걸린 시간 |
| `outcome` | `ok`, `refused`(서버나 정책이 거절, `code`에 이유), `invalid`(잘못된 입력), `denied`(권한 없음), `timeout`(조회 시간 초과), `limited`(호출 한도 초과), `error`(그 밖의 실패) |
| `code` | 안내나 거절의 코드 (있을 때) |
| `error` | 실패한 호출의 오류 글 앞부분 (300자까지) |
| `reason` | `auth_rejected` 줄에서, 로그인을 거절한 까닭 (300자까지). 비밀번호와 토큰은 들어가지 않습니다 |
| `rows`, `truncated` | 돌려준 행 수와 잘렸는지 여부 (조회일 때). `truncated`는 잘렸을 때만 적습니다 |
| `statement_sha256` | SQL 문장의 지문(SHA-256의 앞 16자). 같은 문장은 같은 값이라, 문장을 남기지 않아도 호출을 맞춰 볼 수 있습니다 |
| `arguments` | 호출자가 넘긴 값(SQL 문장 포함). 값 하나는 2,000자에서 자릅니다. `AUDIT_LOG_ARGUMENTS=false`면 남기지 않습니다 |
| `session` | 클라이언트가 `X-Query-Session` 헤더로 보낸 대화 구분값. 영문자, 숫자, `_`, `-`로 8~64자입니다. 다른 모양의 값은 버립니다. `small_count`는 같은 대화의 앞선 결과와 견줍니다 |

- `AUDIT_LOG`에 파일을 지정하면 그 파일에만 씁니다. logrotate로 파일을 옮기면 같은 이름으로 다시 엽니다.
- 지정하지 않으면 서버 로그(`cloudera_mcp.audit`)에 같은 줄이 남습니다.
- 비밀번호와 토큰은 어디에도 남지 않습니다.

## 더 볼 곳

- 설치한 뒤와 설정을 바꾼 뒤의 점검: [접속 점검](install.md#check), [사용자 계정으로 확인](install.md#check-as-user)
- 서비스로 띄우기: [상시 실행과 원격 접속](install.md#service)
- 호출 한도, 로그인 실패 한도, 조회 한도: [설정](configuration.md#limits)
