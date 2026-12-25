# Operations

[Documentation](README.md) | [한국어](../ko/operations.md)

## Health endpoints

They answer without credentials. Load balancers and monitoring tools use them.

| Address | Meaning |
|---|---|
| `/healthz` | The server is up. It reports the version, the authentication methods and the number of tools |
| `/readyz` | The server has its own identity for reaching the cluster (a Kerberos ticket). Without one the answer is 503 |
| `/.well-known/oauth-protected-resource/mcp` | The metadata document a client reads to find the sign-in server. It is also answered at the address without `/mcp` |

## Audit log

Tool calls and refused sign-ins are written as JSON, one to a line: who, which tool, how it ended, how long it took.
**What a tool returned (the data that was read) is not written.**

```json
{"time": "2026-12-24T03:25:44.316Z", "event": "tool_call", "user": "analyst", "client": "10.0.0.15", "tool": "impala_execute_query",
 "outcome": "refused", "code": "query.read_only", "duration_ms": 4, "statement_sha256": "885dc60831b23fb5",
 "arguments": {"query": "..."}, "error": "refused[query.read_only]: ..."}
```

| Field | Meaning |
|---|---|
| `time`, `user`, `client` | When (UTC), the cluster user, and the network address the request came from |
| `event` | `tool_call` (a tool call) or `auth_rejected` (a refused sign-in) |
| `tool`, `duration_ms` | The tool that was called, and how long the call took |
| `outcome` | `ok`, `refused` (the server or a policy refused; the reason is in `code`), `invalid` (bad input), `denied` (no permission), `timeout` (the query ran too long), `limited` (over the call limit), `error` (any other failure) |
| `code` | The notice or refusal code, when there is one |
| `error` | For a call that failed, the start of the error text (300 characters at most) |
| `reason` | On an `auth_rejected` line, why the sign-in was refused (300 characters at most). It holds no password and no token |
| `rows`, `truncated` | The number of rows returned and whether they were cut off (for a query). `truncated` is written only when it is true |
| `statement_sha256` | A fingerprint of the SQL statement (the first 16 characters of its SHA-256). The same statement gives the same value, so calls can be matched without keeping the statement |
| `arguments` | What the caller passed in (the SQL statement included), each value cut at 2,000 characters. Not written when `AUDIT_LOG_ARGUMENTS=false` |
| `session` | The conversation identifier the client sent in the `X-Query-Session` header: 8 to 64 letters, digits, `_` or `-`. A value of another form is dropped. `small_count` holds a result against the earlier ones of the same conversation |

- When `AUDIT_LOG` names a file, the lines go to that file only. When logrotate moves the file away, it is opened again under the same name.
- Otherwise the same lines go to the server's log (`cloudera_mcp.audit`).
- Passwords and tokens are written nowhere.

## See also

- Checks after installing and after changing settings: [Connection check](install.md#check), [Checking as a user](install.md#check-as-user)
- Running as a service: [Running as a service, and remote access](install.md#service)
- The call limit, the limit on failed sign-ins, the query limits: [Settings](configuration.md#limits)
