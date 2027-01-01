# cloudera-mcp-chat

[English](README.md) | 한국어

**cloudera-mcp**는 여러 사용자가 함께 쓰는 Cloudera용 MCP 서버입니다. AI 클라이언트(Claude Code, Claude Desktop, 직접 만든 에이전트)가 이 서버에 붙어 Impala, Ranger, Atlas, Semantic Search 도구를 씁니다.
모든 호출은 **요청한 사용자의 권한으로** 실행됩니다. 무엇이 허용되는지는 Ranger가 사용자별로 정합니다. 모든 도구는 읽기만 합니다.

```
MCP 클라이언트 ──(사용자의 토큰이나 비밀번호)──▶ cloudera-mcp ──(프록시 계정 + doAs=사용자)──▶ Impala / Ranger / Atlas
```

- **누구를 위한 것인가**: Impala, Ranger, Atlas가 있는 Cloudera 클러스터를 운영하면서, AI 클라이언트가 사용자 각자의 권한으로 쓰게 하려는 곳.
- **도구**: 26개이고 모두 읽기 전용입니다. `whoami`, Impala 6개, Ranger 6개, Atlas 9개, Semantic Search 4개. 도구마다 예시와 함께 [도구 명세](docs/ko/tools.md)에 있습니다.
- **로그인**: Knox 토큰, LDAP 아이디와 비밀번호, 또는 회사의 로그인 서버(OAuth).
- **필요한 것**: Python 3.11 이상. 클러스터에 붙일 때는 프록시 계정(Kerberos keytab 또는 서비스 계정).
- **상태**: 버전 2.1.1 (2027-01-01). 클러스터 한 곳(CDP 7.3.3)에서 시험했습니다. [CHANGELOG](CHANGELOG.ko.md)를 보세요.
- **언어**: 문서는 영어와 한국어로 있습니다. 서버가 사용자에게 보여 주는 문장(거절, 안내)은 기본이 한국어입니다. [결과 정책](docs/ko/policies.md)을 보세요.

## 빠른 시작

테스트에는 클러스터가 필요 없습니다.

```bash
git clone https://github.com/Suya1618/cloudera-mcp-chat.git && cd cloudera-mcp-chat
python3 -m venv .venv && .venv/bin/pip install -e 'mcp[dev]'
cd mcp && ../.venv/bin/python -m pytest
```

- 클러스터 없이 서버를 띄우고 불러 보기: [클러스터 없이 띄워 보기](docs/ko/install.md#try).
- 클러스터 옆에 설치하기: [설치와 실행](docs/ko/install.md).
- 설정을 질문으로 받아 클러스터에 확인하고 파일로 쓰기: [설정 위저드](docs/ko/install.md#setup) (`cloudera-mcp setup`).
- Claude Code, Claude Desktop, 직접 만든 프로그램 붙이기: [클라이언트 연결](docs/ko/clients.md).
- 그 밖의 내용은 [문서](docs/ko/README.md)에 있습니다.

## 이 저장소에 있는 것

Cloudera용 프로그램을 한 폴더에 둡니다. 설치는 따로 합니다.

| 폴더 | 프로그램 | 실행 명령 |
|---|---|---|
| [mcp/](mcp/README.ko.md) | MCP 서버. Impala, Ranger, Atlas, Semantic Search 도구를 요청한 사용자 권한으로 실행 | `cloudera-mcp`, `cloudera-mcp-bridge` |
| chat/ | 웹 채팅. MCP 서버에 주소로 접속해 그 도구로 답함. **아직 공개 전**이며, 범용화를 마치면 이곳에 넣음 | `cloudera-chat` |

- 챗봇은 MCP 서버의 코드를 쓰지 않습니다. 한쪽만 설치해도 동작합니다.
- 버전 번호는 둘이 함께 씁니다. 버전마다 바뀐 내용과 올릴 때 할 일은 [CHANGELOG.ko.md](CHANGELOG.ko.md)에 있습니다.
- `constraints.txt`: 설치할 패키지 버전입니다. 어느 사이트나 같은 버전으로 설치할 때 씁니다. 버전의 출처는 파일 머리에 적혀 있습니다.
- `docs/`: 문서입니다. MCP 서버 문서는 [docs/ko/](docs/ko/README.md)에 주제별로 있습니다(설치와 실행, 인증, 클라이언트 연결, 설정, 결과 정책, 운영).
  MCP 도구 명세([한국어](docs/ko/tools.md), [English](docs/en/tools.md))는 코드에서 만들어 냅니다.

## 폴더

**이 저장소**

```
cloudera-mcp-chat/
├── README.md  CHANGELOG.md  SECURITY.md  CONTRIBUTING.md     영문. 한국어는 *.ko.md
├── LICENSE  NOTICE  constraints.txt
├── docs/
│   ├── en/           MCP 서버 문서와 도구 명세, 영문
│   └── ko/           같은 페이지, 한국어
├── mcp/
│   ├── deploy/       서버용 파일: 설정 예시, 서비스 파일, 오프라인 묶음 스크립트
│   ├── docgen/       코드에서 문서를 만드는 스크립트, 한국어 문장, 예시용 가상 클러스터
│   ├── examples/     정책 파일과 사이트 정책 코드의 예시
│   ├── src/cloudera_mcp/
│   └── tests/
└── chat/             웹 채팅 (아직 공개 전)
```

**서버**

```
/opt/cloudera-mcp-chat/
├── app/        받은 코드                                업그레이드 때 교체
├── venv/       실행 환경                                업그레이드 때 교체
├── conf/       설정                                     그대로 두고 백업
│   ├── ca-bundle.pem       클러스터 인증서 묶음 (둘이 같이 씀)
│   ├── mcp/                cloudera-mcp.env, policy.toml, policies/
│   └── chat/               cloudera-chat.env, 프롬프트, 로고
├── secrets/    keytab, TLS 키, 비밀번호·토큰 파일       그대로 두고 백업
├── data/       웹 채팅의 대화 기록                      그대로 두고 백업
├── log/        감사 로그
└── run/        MCP 서버 자신의 Kerberos 티켓            지워져도 다시 생김
```

- 업그레이드는 `app`과 `venv`만 바꿉니다.
- MCP 서버만 설치하면 `conf/chat`과 `data`는 없습니다.

**고객 폴더** (이 저장소 밖에 둡니다)

```
cloudera-mcp-chat-<고객>/
├── versions.txt    그 고객이 쓰는 버전
├── mcp/            서버의 conf/mcp/ 로 그대로 복사
└── chat/           서버의 conf/chat/ 로 그대로 복사
```

- 이 저장소에는 고객 이름, 고객 테이블, 고객 규칙을 넣지 않습니다. 고객마다 다른 것은 설정, 정책 파일, 사이트 정책 코드로 둡니다.
- 키와 비밀번호는 고객 폴더에도 넣지 않습니다. 서버의 `secrets/`에만 둡니다.

## 개발

```bash
python3 -m venv .venv && .venv/bin/pip install -e 'mcp[dev]'
cd mcp && ../.venv/bin/python -m pytest
```

이름 규칙은 [mcp/README.ko.md](mcp/README.ko.md)의 "이름 규칙과 약속"에 있습니다.

고치는 데 참여하는 법은 [CONTRIBUTING](CONTRIBUTING.ko.md)에, 보안 문제를 알리는 법은 [SECURITY](SECURITY.ko.md)에 있습니다.

## 라이선스

[Apache License 2.0](LICENSE)으로 제공합니다. 저작권 표시는 [NOTICE](NOTICE)에 있습니다.

- 저작권: 코오롱베니트 곽동수 (Kolon Benit Co., Ltd., Dong-su Kwak)
- 이 프로그램은 Cloudera의 공식 제품이 아닙니다. Cloudera는 Cloudera, Inc.의 상표입니다.
- 함께 설치되는 패키지는 각자의 라이선스를 따릅니다.
