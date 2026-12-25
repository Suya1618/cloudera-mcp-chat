# 클라이언트 연결

[문서 안내](README.md) | [English](../en/clients.md)

엔드포인트는 `https://<host>:8770/mcp` (streamable HTTP)입니다. `/healthz`는 인증 없이 상태를 돌려줍니다.

**받는 MCP 규격.** 같은 주소에서 두 가지를 모두 받습니다. 설정은 없습니다.

| 규격 | 클라이언트가 하는 일 |
|---|---|
| 2026-07-28 | 연결 절차 없이 요청을 바로 보냅니다. 요청마다 규격과 메서드를 헤더에 적고(`MCP-Protocol-Version`, `Mcp-Method`), 도구 호출은 도구 이름도 적으며(`Mcp-Name`), 본문의 `params._meta`에 규격과 클라이언트 기능을 넣습니다. 클라이언트 라이브러리가 이 일을 모두 해 줍니다 |
| 2025-11-25와 그 이전 (2024-11-05부터) | 연결 절차(`initialize`)를 먼저 합니다. 규격을 적지 않고 요청만 보내는 클라이언트도 받습니다 |

어느 쪽이든 세션을 두지 않습니다. 요청마다 자격증명을 확인하고 그 사용자로 실행합니다.

**직접, 또는 만든 프로그램에서.** 규격을 적지 않은 단순한 요청이 호출을 해 보는 가장 짧은 방법입니다.

```bash
curl -s -X POST https://<host>:8770/mcp -H 'Content-Type: application/json' -H 'Authorization: Bearer <token>' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"whoami","arguments":{}}}'
```

Python용 MCP 라이브러리(`pip install mcp`)를 쓰면 서버가 아는 가장 새 규격으로 붙습니다.

```python
import asyncio

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main():
    async with httpx2.AsyncClient(headers={"Authorization": "Bearer <token>"}) as http:
        async with Client(streamable_http_client("https://<host>:8770/mcp", http_client=http)) as client:
            print([tool.name for tool in (await client.list_tools()).tools])
            print((await client.call_tool("whoami", {})).content[0].text)


asyncio.run(main())
```

**Knox 토큰 받기** (Kerberos 티켓이 있을 때):

```bash
curl -s --negotiate -u : https://<knox-host>:8443/gateway/kt-kerberos/knoxtoken/api/v1/token
```

**Claude Code**

```bash
claude mcp add --transport http cloudera https://<host>:8770/mcp --header "Authorization: Bearer <토큰>"
```

**로그인 서버를 쓰는 서버** (`CALLER_AUTH=oauth`): 헤더 없이 주소만 등록합니다. 클라이언트가 서버의 안내를 따라 로그인 창을 엽니다.

```bash
claude mcp add --transport http cloudera https://<host>:8770/mcp
claude mcp login cloudera          # 브라우저가 열립니다. Claude Code 안에서는 /mcp 로 로그인합니다
```

로그인 서버가 클라이언트 자동 등록을 받지 않으면, 로그인 서버에 앱을 먼저 등록하고 그 ID로 등록합니다.
앱의 돌아올 주소(redirect URI)는 `http://localhost:<포트>/callback`입니다.

```bash
claude mcp add --transport http cloudera https://<host>:8770/mcp --client-id <클라이언트 ID> --callback-port <포트>
```

Claude Code 2.1.352는 규격 2026-07-28로 붙습니다(2026-12-25 확인).

**자체 에이전트, n8n, 사내 챗 UI**: HTTP 헤더에 `Authorization: Bearer <토큰>` 또는 `Authorization: Basic <base64(user:password)>`를 넣습니다.

**Agent Studio, Claude Desktop 등 stdio만 지원하는 클라이언트**: 함께 설치되는 `cloudera-mcp-bridge`를 씁니다.
브리지는 원격 서버의 도구를 stdio로 그대로 노출하고 사용자 자격증명을 전달합니다.
원격 서버에는 규격 2026-07-28로 요청 한 번에 묻고, 그 규격을 모르는 옛 서버에는 이전 방식으로 묻습니다.
Claude Code 2.1.352에 stdio 서버로 등록해 도구 호출까지 확인했습니다(2026-12-25, Bearer 토큰).

클라이언트가 도는 장비에 패키지를 설치하고, 설치된 `cloudera-mcp-bridge`의 경로를 클라이언트에 적습니다.

```bash
python3 -m venv ~/cloudera-mcp
~/cloudera-mcp/bin/pip install 'git+https://github.com/Suya1618/cloudera-mcp-chat.git#subdirectory=mcp'
```

```json
{
  "mcpServers": {
    "cloudera": {
      "command": "/home/<you>/cloudera-mcp/bin/cloudera-mcp-bridge",
      "env": {
        "CLOUDERA_MCP_URL": "https://<host>:8770/mcp",
        "CLOUDERA_MCP_USER": "<아이디>",
        "CLOUDERA_MCP_PASSWORD": "<비밀번호>"
      }
    }
  }
}
```

| 브리지 환경변수 | 용도 |
|---|---|
| `CLOUDERA_MCP_URL` | 서버 주소 (필수) |
| `CLOUDERA_MCP_TOKEN` | Knox 토큰을 그대로 전달 |
| `CLOUDERA_MCP_USER`, `CLOUDERA_MCP_PASSWORD` | LDAP 아이디·비밀번호 전달 |
| `KNOX_TOKEN_URL` | 로컬 Kerberos 티켓으로 Knox 토큰을 받아 쓰고 만료 전에 갱신 (`kerberos` 패키지 필요) |
| `CLOUDERA_MCP_CA_BUNDLE` | 신뢰할 CA 묶음(PEM) |
| `MCP_LOG_LEVEL` | 브리지가 표준 오류로 남기는 로그의 양. 기본값은 `WARNING` |

- 브리지는 설정된 것 가운데 앞의 것을 씁니다. `CLOUDERA_MCP_TOKEN`, 그다음 `CLOUDERA_MCP_USER`와 `CLOUDERA_MCP_PASSWORD`, 그다음 `KNOX_TOKEN_URL`입니다. `CALLER_AUTH=none`인 서버에 붙을 때도 하나는 있어야 합니다.
- 로그인 서버에 로그인하는 기능은 없습니다. `CALLER_AUTH=oauth`만 받는 서버에는 클라이언트를 서버 주소에 직접 붙입니다.
- Kerberos 방식(`KNOX_TOKEN_URL`)은 `kerberos` 패키지와 함께 설치합니다: `'cloudera-mcp[kerberos] @ git+https://github.com/Suya1618/cloudera-mcp-chat.git#subdirectory=mcp'`.
- `uv`가 있으면 `uvx --from 'git+https://github.com/Suya1618/cloudera-mcp-chat.git#subdirectory=mcp' cloudera-mcp-bridge` 한 줄로 설치와 실행을 함께 합니다. 이 방식은 여기서 해 보지 않았습니다.
- 브리지는 명령줄 옵션을 받지 않습니다. 서버가 클라이언트에게 주는 안내 글(`instructions`)은 브리지를 거치면 전달되지 않습니다.
