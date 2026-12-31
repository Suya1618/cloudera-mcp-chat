# Settings

[Documentation](README.md) | [한국어](../ko/configuration.md)

The settings are written in a file, and the server is told where it is with `--env-file`. On an installed server it is `conf/mcp/cloudera-mcp.env`.
[mcp/deploy/cloudera-mcp.env.example](../../mcp/deploy/cloudera-mcp.env.example) lists every setting the server reads.
`cloudera-mcp setup` asks for the settings a new site has to decide, tries them against the cluster, and writes this file: see [Setup wizard](install.md#setup).

In the settings file, text that follows a value and starts with ` #` is a comment, and a value may be written between quotes.
A variable that is already set in the environment wins over the same name in the file. Without `--env-file`, the file named in the environment variable `CLOUDERA_MCP_ENV_FILE` is read.
If a setting with an old name is left, the server does not start and names the new one.

| Settings | The page that explains them |
|---|---|
| Caller authentication, cluster authentication, the sign-in server (`CALLER_AUTH`, `BACKEND_AUTH`, `OAUTH_*`) | [Authentication](authentication.md) |
| Semantic Search (`SEMANTIC_SEARCH_*`) | [Semantic Search](semantic-search.md) |
| Result policies (`POLICY_FILE`) | [Result policies](policies.md) |
| The audit log (`AUDIT_LOG`, `AUDIT_LOG_ARGUMENTS`) | [Operations](operations.md) |
| Remote access and TLS (`MCP_HOST`, `MCP_TLS_CERT`, `MCP_TLS_KEY`) | [Installing and running](install.md#service) |
| Everything else | [The other settings](#other), on this page |

<a id="limits"></a>

## Protective limits

| Setting | Default | What it does |
|---|---|---|
| `RATE_LIMIT_PER_MINUTE` | 300 | The number of tool calls one user may make in a minute. Beyond it, calls are refused with `refused[server.rate_limited]`. 0 lifts the limit |
| `AUTH_FAILURE_LIMIT`, `AUTH_FAILURE_WINDOW_SECONDS` | 10, 300 | When the password for one user name is wrong 10 times within 300 seconds, sign-ins for that name are not accepted for the rest of that time: the answer is HTTP 429 with `Retry-After`. LDAP is not asked meanwhile, so the account is not locked on the LDAP side. Someone who is already signed in can go on for up to `LDAP_CACHE_SECONDS`. 0 switches the counting off |
| `KNOX_AUDIENCE` | none | Left empty, a token issued by this Knox is accepted whatever it was issued for. The server logs a warning when it starts |
| `KNOX_LEEWAY_SECONDS` | 30 | The clock difference between servers allowed when checking a token's expiry |
| `MCP_ALLOWED_HOSTS` | none | The host names the server answers to (`mcp.example.com`, `mcp.example.com:*`). When it is set, a request to `/mcp` that passed authentication but was sent to another `Host` is refused with 421, and one whose `Origin` header (a browser) is not in `MCP_ALLOWED_ORIGINS` with 403. The health endpoints answer regardless. `MCP_ALLOWED_ORIGINS` does nothing without `MCP_ALLOWED_HOSTS` |

## Query check and limits

The read-only check of `impala_execute_query` is there to prevent mistakes. The security boundary is Ranger.
The check reads the SQL word by word. It refuses a write statement that begins like a query, such as `WITH ... INSERT`, and leaves the text inside quotes alone.

Query limits:

| Limit | Setting | Default | Beyond it |
|---|---|---|---|
| Run time | `IMPALA_TIMEOUT_SECONDS` (passed to Impala as `EXEC_TIME_LIMIT_S`) | 120 seconds | Impala stops the query, and the server reports `query.timeout` |
| Rows | `QUERY_DEFAULT_LIMIT`, `QUERY_MAX_LIMIT` | 200, 5000 | The rows are cut off, with `truncated: true` |
| Length of one value | `QUERY_MAX_CELL_CHARS` | 10,000 characters | The value is cut, and `size_limited.values_cut` holds how many |
| Size of the whole result | `QUERY_MAX_RESULT_CHARS` | 2,000,000 characters | Rows at the end are dropped, and `size_limited.rows_dropped` holds how many |

`IMPALA_QUERY_OPTIONS` adds Impala query options to every query (for example `REQUEST_POOL=analysts,MEM_LIMIT=4g`).
An `EXEC_TIME_LIMIT_S` written there takes the place of `IMPALA_TIMEOUT_SECONDS`, and 0 lifts the time limit.
With several Impala coordinators, when one cannot be reached the server moves on to the next.

## Switching tools off

A tool named in `DISABLED_TOOLS` is not registered. With `*`, as in `ranger_*`, all the tools of one service are switched off at once.
A name that matches no tool keeps the server from starting, and the server says why.
Every tool carries the MCP standard's read-only mark (`readOnlyHint`), so a client treats it as a tool that may run without confirmation.

<a id="other"></a>

## The other settings

The settings that no other page explains.

| Setting | Default | What it does |
|---|---|---|
| `MCP_HOST`, `MCP_PORT` | `127.0.0.1`, 8770 | The address and the port the server listens on |
| `MCP_PUBLIC_URL` | none | The server's address as clients see it (`https://mcp.example.com:8770`). `CALLER_AUTH=oauth` needs it |
| `MCP_LOG_LEVEL` | `INFO` | How much the server writes to its log (standard error; under systemd, the journal) |
| `ALLOWED_USERS` | none | When it is set, only these users may call. Anyone else who signs in gets HTTP 403 |
| `DEV_USER` | none | The user every request runs as with `CALLER_AUTH=none` |
| `KNOX_JWKS_URL`, `KNOX_JWKS_FILE` | none | Where the signing keys of Knox are: the address, or a file for a server that cannot reach Knox |
| `KNOX_ISSUER` | `KNOXSSO` | The issuer a Knox token must carry |
| `KNOX_TOKEN_URL` | none | The address where a Kerberos ticket gets a Knox token. The server does not call it: it tells clients where it is |
| `LDAP_URL`, `LDAP_USER_DN_PATTERN` | none | The directory, and how a user name becomes the name to bind with (`{user}` is replaced). Write `ldaps://`: with `ldap://` the password crosses the network unencrypted |
| `LDAP_TIMEOUT_SECONDS`, `LDAP_CACHE_SECONDS` | 10, 300 | How long the directory is waited for, and how long a successful sign-in is remembered. With 0 the directory is asked on every request |
| `LDAP_PROFILE_ATTRIBUTES` | none | Attributes of the user's own directory entry that `whoami` reports, written `name=ldapAttribute` |
| `KRB_KEYTAB`, `KRB_PRINCIPAL` | none | The keytab and the principal of the proxy account (`BACKEND_AUTH=kerberos`) |
| `KRB_CCACHE` | under the account's home folder | Where the server keeps its own ticket. In the standard layout it is `run/krb5cc_mcp` |
| `KRB_RENEW_SECONDS` | 14400 | How often a new ticket is taken from the keytab |
| `BACKEND_USER`, `BACKEND_PASSWORD_FILE` | none | The service account and the file that holds its password (`BACKEND_AUTH=basic`). `BACKEND_PASSWORD` holds the password itself, for use as an environment variable |
| `IMPERSONATE` | `true` | With `false`, every call runs as the server's own account and not as the caller, and Ranger no longer tells users apart. Leave it `true` |
| `CA_BUNDLE` | the system's certificates | The certificates to trust for Knox, LDAP, Impala, Ranger and Atlas (PEM) |
| `HTTP_TIMEOUT_SECONDS` | 30 | How long Ranger, Atlas, Knox and Semantic Search are waited for |
| `IMPALA_HOSTS`, `IMPALA_PORT` | none, 28000 | The Impala coordinators and their HiveServer2 HTTP port |
| `IMPALA_HTTP_PATH`, `IMPALA_USE_SSL`, `IMPALA_KRB_SERVICE` | `cliservice`, `true`, `impala` | How the connection to Impala is made |
| `IMPALA_DATABASE` | `default` | The database used when a call names none |
| `RANGER_URL`, `ATLAS_URL` | none | The addresses of Ranger Admin and of Atlas |
| `QUERY_NOT_IN_NULL_GUARD` | `false` | With `true`, the list of an `x NOT IN (SELECT ...)` is checked before the statement runs and its empty values are left out, because one empty value makes such a statement return nothing. This changes the statement that runs, and the result names it in `policy.executed_statement` |
| `SEMANTIC_SEARCH_MAX_HITS` | 50 | The most documents one search returns |

- A service whose address is empty is left out, and its tools are not offered. At least one of `IMPALA_HOSTS`, `RANGER_URL`, `ATLAS_URL` and the Semantic Search addresses must be set.

**The document of `atlas_get_ontology`.** The tool builds one document from Atlas: the tables and columns of a database with their comments, glossary terms and classifications.
The server tells clients to read it before they write SQL for a business question. The headings and labels of the document are written in Korean.

| Setting | Default | What it does |
|---|---|---|
| `ONTOLOGY_GLOSSARIES` | all | The glossaries to read |
| `ONTOLOGY_TABLE_TYPES` | `iceberg_table,hive_table` | The Atlas types taken as tables |
| `ONTOLOGY_EXCLUDE_TABLES` | none | Tables left out of the document |
| `ONTOLOGY_RESTRICTED_CLASSIFICATIONS` | none | A table with one of these classifications is listed as "do not use", without its columns |
| `ONTOLOGY_HIDDEN_CLASSIFICATION_PREFIXES` | none | Classifications whose names start like this stay out of the document (`MASK_`, for example) |
| `ONTOLOGY_CODE_TABLE` | none | A table of code values to add to the document, written `table:group_id,group_name,code,name,sort` |
| `ONTOLOGY_CACHE_SECONDS` | 300 | How long the document is kept before it is built again |
