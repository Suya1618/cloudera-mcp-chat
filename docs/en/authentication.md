# Authentication

[Documentation](README.md) | [한국어](../ko/authentication.md)

The server settles two things separately. Caller authentication is how it finds out who is asking. Cluster authentication is how the server itself signs in to the cluster.

## Options

| Kind | Setting | Value | What it does |
|---|---|---|---|
| Caller authentication | `CALLER_AUTH` | `knox` | Verifies `Authorization: Bearer <Knox JWT>` with the Knox JWKS and takes `sub` as the user |
| | | `ldap` | Checks the user name and password of `Authorization: Basic` by binding to LDAP |
| | | `oauth` | Verifies `Authorization: Bearer <sign-in server token>` with that server's signing keys. See [Sign-in server (OAuth)](#oauth) |
| | | `knox,ldap` | Several values separated by commas: all of them are accepted |
| | | `none` | Runs every request as `DEV_USER`. For development |
| Cluster authentication | `BACKEND_AUTH` | `kerberos` | Connects with the proxy account's keytab (a Kerberos cluster) |
| | | `basic` | Connects with the user name and password of a service account (a cluster without Kerberos) |

- All the settings are in [mcp/deploy/cloudera-mcp.env.example](../../mcp/deploy/cloudera-mcp.env.example). Every setting the server reads is listed there.
- The settings for the limit on failed sign-ins and for checking Knox tokens are in [Protective limits, in Settings](configuration.md#limits).
- Only Semantic Search forwards the credentials the user sent to Knox. See [Semantic Search](semantic-search.md).
- How to give the credentials in a client is in [Connecting clients](clients.md).
- Left unset, `CALLER_AUTH` is `knox` and `BACKEND_AUTH` is `kerberos`. The settings of each way (`KNOX_*`, `LDAP_*`, `KRB_*`, `BACKEND_*`) are explained in [The other settings](configuration.md#other).
- When `ALLOWED_USERS` is set, a user who is not in it gets HTTP 403 after signing in.
- `BACKEND_AUTH=basic` has been run against one cluster, which uses Kerberos: Impala, Ranger and Atlas took the service account's password. Acting for a user was seen refused only, as that account had no proxy user settings. Whether Ranger and Atlas let an account that signs in with a password act for a user has not been seen: check it with `--check-user` on your cluster.

<a id="oauth"></a>

## Sign-in server (OAuth)

`CALLER_AUTH=oauth` accepts tokens issued by your company's sign-in server (OAuth 2.1, OpenID Connect).
An MCP client that signs in with OAuth, as Claude does, needs only the server's address. The client opens the sign-in window, and every user comes in with their own account.

```
① client ──(a call without a token)──▶ cloudera-mcp        401 + the address of the metadata document
② client ──(reads the metadata)──────▶ cloudera-mcp        the address of the sign-in server (OAUTH_ISSUER)
③ user   ──(signs in, in a browser)──▶ sign-in server      a token for this server is issued
④ client ──(Bearer token)────────────▶ cloudera-mcp        signature, issuer, audience and expiry checked → runs as the cluster user
```

This server does not take sign-ins itself. It tells where the sign-in server is (①②) and verifies the token that server gave (④).
The sign-in server is not part of this product. Connect the one you already use, such as Microsoft Entra ID, Okta or Keycloak.

| Setting | Default | Meaning |
|---|---|---|
| `OAUTH_ISSUER` | (required) | The issuer address of the sign-in server. Write it exactly as the sign-in server writes it (down to a trailing `/`). It must equal the token's `iss`, and it must be an `https` address (`http` only for `localhost`) |
| `MCP_PUBLIC_URL` | (required) | This server's address as clients see it. Used in the metadata document and to check a token's audience |
| `OAUTH_AUDIENCE` | `MCP_PUBLIC_URL` + `/mcp` | The value that must be in the token's `aud`. If the sign-in server puts another value there, write that value. Several values may be listed, separated by commas: a token needs one of them |
| `OAUTH_JWKS_URL`, `OAUTH_JWKS_FILE` | none | The address or the file of the signing keys. Left empty, they are found from the issuer address |
| `OAUTH_USER_CLAIM` | `preferred_username` | The claim of the token that names the user |
| `OAUTH_USER_DOMAINS` | none | For an address in one of the domains listed here, the part before `@`, in lower case, is the cluster user |
| `OAUTH_USER_MAP_FILE` | none | A table (TOML) for the people the rule does not fit |
| `OAUTH_SCOPES` | none | Scope names to announce to clients. The server does not check the scopes of a token |
| `OAUTH_LEEWAY_SECONDS` | 30 | The clock difference allowed when checking a token's expiry |

**When a token is accepted.** If any one of these fails, the answer is 401.

- It is signed with a key the sign-in server publishes (only the RS, PS and ES families are accepted).
- `iss` equals `OAUTH_ISSUER`.
- `aud` holds this server. **A token the same sign-in server issued for another service is not accepted.** This check cannot be switched off.
- It has not expired.

**How the user of the token becomes the cluster user, in this order.**

1. If the user is in `OAUTH_USER_MAP_FILE`, the name written there
2. If it is an address in a domain listed in `OAUTH_USER_DOMAINS`, the part before `@` (`Kim@example.com` → `kim`)
3. Otherwise the value as it is

If the result does not look like a user name, the request is refused. An address in a domain that is not listed is refused, not guessed.

```toml
# conf/mcp/oauth-users.toml: read again, without a restart, when the file changes
[users]
"kim.minsu@example.com" = "mskim"
"0b7e-opaque-id" = "analyst"
```

**Things to know**

- Semantic Search does not open for a user who came in with `oauth`. The token is for this server, so it is not passed on to Knox.
- `ALLOWED_USERS`, the call limit and the audit log go by the cluster user name that the token's user was changed into.
- Switched on together with `knox`, the server looks at a token's issuer to decide which way to verify it.
- If the server cannot find the sign-in server's signing keys, it accepts no tokens, and looks again after 30 seconds. Keys it has already fetched are kept for a few minutes, so a sign-in server that goes away is noticed with that delay. On a network from which it cannot be reached, use `OAUTH_JWKS_FILE`.
- OAuth settles only who the user is. The way from the client to this server's address (the network connection) has to be opened separately.

**What was tested.**

- A test checks that the client of the official MCP SDK, given only the address, goes through ① to ④ and calls a tool (`mcp/tests/test_oauth_flow.py`).
- Claude Code 2.1.352 was connected by hand (2026-12-25, with MCP revision 2026-07-28). The sign-in server was a test one, and a test stand-in took the place of the cluster.

| Case | Result |
|---|---|
| Registering the address only, then signing in | Automatic client registration, PKCE, and tool calls with a token whose audience (`resource`) is this server's address |
| The sign-in server does not accept automatic registration | When the server is registered with a client ID made beforehand, sign-in and tool calls work. When it is registered without an ID, Claude Code explains what to do |
| Token expired, with a refresh token | Claude Code gets a new token without signing in again, and stays connected |
| Token expired, without a refresh token | Claude Code shows that a sign-in is needed. After signing in again it is connected |

- Calling the tools of a real cluster as the signed-in user was confirmed (2026-12-25, with a test sign-in server).
  The name changed by `OAUTH_USER_DOMAINS` became the cluster user, and the results of Impala and Ranger differed from user to user.
  A token for another service, a token without an audience, a user of another domain and an expired token were refused with 401.
- It has not yet been connected to a real sign-in server product (Entra ID, Okta, Keycloak), to Claude Desktop, or to a claude.ai connector.

**Example settings for Entra ID** (from Anthropic's documentation; not tested)

```
OAUTH_ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0
OAUTH_AUDIENCE=<client ID of the API app>        # a v2 token carries the app ID in aud
OAUTH_USER_CLAIM=preferred_username
OAUTH_USER_DOMAINS=<your company's domain>
```
