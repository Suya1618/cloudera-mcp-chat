# cloudera-mcp documentation

English | [한국어](../ko/README.md)

An MCP server for Cloudera that many users share. It offers tools for Impala, Ranger, Atlas and Semantic Search,
and runs every call **with the permissions of the user who asked**. Ranger decides, user by user, what is allowed. Every tool is read-only.

```
MCP client ──(Knox token, LDAP user name and password, or sign-in server token)──▶ cloudera-mcp ──(proxy account + doAs=user)──▶ Impala / Ranger / Atlas
```

- The user's credentials are not passed to Impala, Ranger or Atlas. The server checks who the user is, connects with its proxy account, and names the user with `doAs`.
- Only Semantic Search works differently: the credentials the user sent are forwarded to Knox. See [Semantic Search](semantic-search.md).
- A request that fails authentication ends with 401 before any tool runs.

## Pages

| Page | What it covers |
|---|---|
| [Installing and running](install.md) | Preparing the cluster, installing, the setup wizard, the connection check, checking as a user, running as a service, upgrading |
| [Authentication](authentication.md) | Caller authentication and cluster authentication, the sign-in server (OAuth) |
| [Connecting clients](clients.md) | The address and the MCP revisions, Knox tokens, Claude Code, the stdio bridge |
| [Settings](configuration.md) | The settings file, protective limits, query limits, switching tools off |
| [Semantic Search](semantic-search.md) | How it goes through Knox, preparing the cluster, things to know |
| [Result policies](policies.md) | The policy file, the built-in policies, site policies, the result format and the codes |
| [Operations](operations.md) | Health endpoints, the audit log |
| [Tool reference](tools.md) | For every tool: its arguments, its result fields, the notice and refusal codes |

- What changed in each version, and what to do when upgrading, is in the [CHANGELOG](../../CHANGELOG.md).
- The code layout, the naming rules and the tests are in [mcp/README.md](../../mcp/README.md).
- The web chat is a separate program. It is not published yet.
- How to report a security problem is in [SECURITY](../../SECURITY.md); how to take part in changing the code is in [CONTRIBUTING](../../CONTRIBUTING.md).
- The license is the [Apache License 2.0](../../LICENSE). This program is not an official Cloudera product.
