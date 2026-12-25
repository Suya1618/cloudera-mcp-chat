# Security policy

English | [한국어](SECURITY.ko.md)

## Reporting a vulnerability

Please do not report a security problem in a public issue.

- Use GitHub's private vulnerability reporting: on the **Security** tab of the repository, choose **Report a vulnerability**. Only the maintainers see the report.
- Say which version it is (`/healthz` shows it), how the server is set up (`CALLER_AUTH`, `BACKEND_AUTH`, which services), and how to reproduce the problem.
- Leave out passwords, tokens, keytabs, real host names and real data. A made-up example is enough.

This project is maintained without a support contract. Reports are read and answered as soon as the maintainers can, and no response time is promised.

## Supported versions

Security fixes go into the latest release. Earlier releases are not fixed: upgrade to the latest.

## What the server upholds

A way around any of these is a vulnerability, and we want to hear about it.

- **Every call runs as the caller.** A request without valid credentials ends with 401 before any tool runs. A tool call reaches Impala, Ranger and Atlas as the user who was authenticated (`doAs`), and what that user may see is decided there, by Ranger. This holds with `IMPERSONATE=true`, the default.
- **One user never gets another user's permissions.** Nothing of one caller (credentials, session cookies) is carried into another caller's request.
- **The tools only read.** No tool changes data, policies or metadata.
- **Credentials stay where they belong.** They are not passed to Impala, Ranger or Atlas, and they are written to no log. For Semantic Search alone, the credentials the caller sent are forwarded to the Knox address set for that kind of credential: see [Semantic Search](docs/en/semantic-search.md).
- **A token for another service is not accepted** when a sign-in server (OAuth) is used. The check of the token's audience cannot be switched off.
- **The audit log does not hold results.** It records who called which tool and how the call ended.

## What is not a security boundary

- **The read-only check on SQL** is there to prevent mistakes. The boundary is Ranger: a statement that got past the check would still run with the user's own permissions. Such a statement is a bug, and an ordinary issue is the place to report it.
- **Result policies** apply only to queries that go through `impala_execute_query` of this server. They do not restrict a user who can reach the cluster directly (Hue, JDBC).
- **A Knox token is not checked with Knox.** The server verifies the signature, the issuer and the expiry itself. A token that was revoked in Knox is accepted until it expires.
- **Leaving indices out of the Semantic Search index list** keeps the list short. It does not block access.

## Outside this project

- A problem in Impala, Ranger, Atlas, Knox, Semantic Search or another part of the cluster: report it to Cloudera.
- A problem in a package this server uses: report it to that package. Tell us as well if the way this server uses the package makes the problem reachable.
- A setting the documentation calls unsafe: `CALLER_AUTH=none` (for development), `IMPERSONATE=false` (every call runs as the server's own account), LDAP authentication opened to other machines without TLS, or `LDAP_URL` written with `ldap://` (the password reaches the directory unencrypted).

## Settings worth checking

| Setting | Why |
|---|---|
| `MCP_TLS_CERT`, `MCP_TLS_KEY` | With LDAP authentication the password travels with every request. Do not accept remote clients without TLS |
| `KNOX_AUDIENCE` | Left empty, a token this Knox issued is accepted whatever it was issued for |
| `MCP_ALLOWED_HOSTS`, `MCP_ALLOWED_ORIGINS` | A request that passed authentication is answered only if it was sent to one of the server's own host names |
| `IMPERSONATE` | Leave it `true`. With `false` every call runs as the server's own account |
| `LDAP_URL` | Write it with `ldaps://` |
| `ALLOWED_USERS` | A list of the users allowed, on top of authentication |
| `AUDIT_LOG`, `AUDIT_LOG_ARGUMENTS` | Keeps a record of the calls. The SQL text can be left out where it must not be kept |
| `RATE_LIMIT_PER_MINUTE`, `AUTH_FAILURE_LIMIT` | Limits on the calls of one user and on wrong passwords |

Keep the settings file readable by the server's account only (`chmod 600`), and `secrets/` closed to everyone else (`chmod 700`).
The details are in [Settings](docs/en/configuration.md) and [Installing and running](docs/en/install.md).
