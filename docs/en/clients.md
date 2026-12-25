# Connecting clients

[Documentation](README.md) | [한국어](../ko/clients.md)

The endpoint is `https://<host>:8770/mcp` (streamable HTTP). `/healthz` returns the status without authentication.

**MCP revisions accepted.** Both are accepted at the same address. There is nothing to set.

| Revision | What the client does |
|---|---|
| 2026-07-28 | Sends requests straight away, with no connection step. Every request names the revision and the method in headers (`MCP-Protocol-Version`, `Mcp-Method`), a tool call names the tool as well (`Mcp-Name`), and the body carries the revision and the client's capabilities in `params._meta`. A client library does all of this |
| 2025-11-25 and earlier (from 2024-11-05) | Does the connection step (`initialize`) first. A client that sends requests without naming a revision is accepted too |

Either way there is no session. Every request has its credentials checked, and runs as that user.

**By hand, or from your own program.** A plain request that names no revision is the shortest way to try a call:

```bash
curl -s -X POST https://<host>:8770/mcp -H 'Content-Type: application/json' -H 'Authorization: Bearer <token>' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"whoami","arguments":{}}}'
```

With the MCP library for Python (`pip install mcp`), which speaks the newest revision the server knows:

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

**Getting a Knox token** (when you have a Kerberos ticket):

```bash
curl -s --negotiate -u : https://<knox-host>:8443/gateway/kt-kerberos/knoxtoken/api/v1/token
```

**Claude Code**

```bash
claude mcp add --transport http cloudera https://<host>:8770/mcp --header "Authorization: Bearer <token>"
```

**A server that uses a sign-in server** (`CALLER_AUTH=oauth`): register the address only, with no header. The client follows the server's directions and opens the sign-in window.

```bash
claude mcp add --transport http cloudera https://<host>:8770/mcp
claude mcp login cloudera          # a browser opens. Inside Claude Code, sign in with /mcp
```

If the sign-in server does not accept automatic client registration, register an app with the sign-in server first, then add this server in the client with that app's ID.
The app's redirect URI is `http://localhost:<port>/callback`.

```bash
claude mcp add --transport http cloudera https://<host>:8770/mcp --client-id <client ID> --callback-port <port>
```

Claude Code 2.1.352 connects with revision 2026-07-28 (checked 2026-12-25).

**Your own agent, n8n, an in-house chat UI**: put `Authorization: Bearer <token>` or `Authorization: Basic <base64(user:password)>` in the HTTP header.

**Clients that support only stdio, such as Agent Studio and Claude Desktop**: use `cloudera-mcp-bridge`, which is installed with the server.
The bridge offers the remote server's tools over stdio as they are, and passes the user's credentials on.
It asks the remote server in one request, with revision 2026-07-28, and asks an older server that does not know that revision the earlier way.
It was registered in Claude Code 2.1.352 as a stdio server and checked through to a tool call (2026-12-25, with a Bearer token).

Install the package on the machine the client runs on, and give the client the path of the `cloudera-mcp-bridge` it installs.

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
        "CLOUDERA_MCP_USER": "<user name>",
        "CLOUDERA_MCP_PASSWORD": "<password>"
      }
    }
  }
}
```

| Bridge environment variable | Use |
|---|---|
| `CLOUDERA_MCP_URL` | The server's address (required) |
| `CLOUDERA_MCP_TOKEN` | Passes a Knox token on as it is |
| `CLOUDERA_MCP_USER`, `CLOUDERA_MCP_PASSWORD` | Pass an LDAP user name and password on |
| `KNOX_TOKEN_URL` | Gets a Knox token with the local Kerberos ticket, and renews it before it expires (needs the `kerberos` package) |
| `CLOUDERA_MCP_CA_BUNDLE` | The CA bundle to trust (PEM) |
| `MCP_LOG_LEVEL` | How much the bridge logs, to standard error. The default is `WARNING` |

- The bridge uses the first of these that is set: `CLOUDERA_MCP_TOKEN`, then `CLOUDERA_MCP_USER` with `CLOUDERA_MCP_PASSWORD`, then `KNOX_TOKEN_URL`. One of them must be set, also for a server with `CALLER_AUTH=none`.
- It cannot sign in to a sign-in server. A client of a server that accepts only `CALLER_AUTH=oauth` connects to the server's address itself.
- For the Kerberos way (`KNOX_TOKEN_URL`), install it with the `kerberos` package: `'cloudera-mcp[kerberos] @ git+https://github.com/Suya1618/cloudera-mcp-chat.git#subdirectory=mcp'`.
- With `uv`, `uvx --from 'git+https://github.com/Suya1618/cloudera-mcp-chat.git#subdirectory=mcp' cloudera-mcp-bridge` installs and runs it in one step. This form has not been tried here.
- The bridge takes no options on its command line, and the server's guidance text for clients (`instructions`) does not pass through it.
