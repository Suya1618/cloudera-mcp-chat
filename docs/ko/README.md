# cloudera-mcp 문서

[English](../en/README.md) | 한국어

여러 사용자가 함께 쓰는 Cloudera용 MCP 서버입니다. Impala, Ranger, Atlas, Semantic Search 도구를 제공하고,
모든 호출을 **요청한 사용자 본인 권한**으로 실행합니다. 허용 여부는 Ranger가 사용자별로 판단합니다. 도구는 모두 읽기 전용입니다.

```
MCP 클라이언트 ──(Knox 토큰, LDAP 아이디·비밀번호, 또는 로그인 서버 토큰)──▶ cloudera-mcp ──(프록시 계정 + doAs=사용자)──▶ Impala / Ranger / Atlas
```

- Impala, Ranger, Atlas에는 사용자 자격증명을 넘기지 않습니다. 사용자를 확인한 뒤 프록시 계정으로 접속하고 `doAs`로 사용자를 지정합니다.
- Semantic Search만 방식이 다릅니다. 사용자가 보낸 자격증명을 Knox로 전달합니다. [Semantic Search](semantic-search.md)를 보세요.
- 인증에 실패한 요청은 도구가 실행되기 전에 401로 끝납니다.

## 문서 목록

| 문서 | 내용 |
|---|---|
| [설치와 실행](install.md) | 클러스터 준비, 설치, 설정 위저드, 접속 점검, 사용자 계정으로 확인, 상시 실행, 업그레이드 |
| [인증](authentication.md) | 호출자 인증과 클러스터 인증, 로그인 서버(OAuth) |
| [클라이언트 연결](clients.md) | 주소와 MCP 규격, Knox 토큰, Claude Code, stdio 브리지 |
| [설정](configuration.md) | 설정 파일, 보호 한도, 조회 한도, 도구 끄기 |
| [Semantic Search](semantic-search.md) | Knox를 거치는 방식, 클러스터 준비, 알아 둘 점 |
| [결과 정책](policies.md) | 정책 파일, 포함된 정책, 사이트 전용 정책, 결과 형식과 코드 |
| [운영](operations.md) | 상태 확인 주소, 감사 로그 |
| [도구 명세](tools.md) | 도구마다의 인자, 결과 항목, 안내와 거절 코드 |

- 버전마다 바뀐 내용과 올릴 때 할 일은 [CHANGELOG](../../CHANGELOG.ko.md)에 있습니다.
- 코드 구조, 이름 규칙, 테스트는 [mcp/README.ko.md](../../mcp/README.ko.md)에 있습니다.
- 웹 채팅은 별도 프로그램입니다. 아직 공개 전입니다.
- 보안 문제를 알리는 법은 [SECURITY](../../SECURITY.ko.md)에, 고치는 데 참여하는 법은 [CONTRIBUTING](../../CONTRIBUTING.ko.md)에 있습니다.
- 라이선스는 [Apache License 2.0](../../LICENSE)입니다. 이 프로그램은 Cloudera의 공식 제품이 아닙니다.
