# Changelog

English | [한국어](CHANGELOG.ko.md)

What changed in the MCP server (`cloudera-mcp`). The web chat (`cloudera-chat`) shares the version number; it is not published yet, and what changed in it is kept in its own folder.

| Number | Raised when |
|---|---|
| First | A change that makes those who use it edit their settings or their code |
| Middle | A new feature. What was in use keeps working |
| Last | A fix |

Which changes raise the first number is in "Naming rules and promises" of [mcp/README.md](mcp/README.md).

## 2.1.2 (not released yet)

Nothing to do when upgrading.

- **`--check` does not make the audit log file.** With `AUDIT_LOG` set, a check opened the file as the server does, which makes a file that is not there yet. Run by root, it left a file of root's: the server's account could not write to it, and the server did not start. A check now looks whether the account that runs it could write the file, and leaves the folder as it found it. If an earlier check left such a file, the server names it when it starts: give the file to the server's account, or remove it if it is empty.
- **Setup wizard: step 7 does not speak of a Kerberos ticket where the server signs in with a password.** In the standard layout the question asked about the audit log and the ticket together. It now asks about what it would set: the audit log, the ticket, or both. Outside the standard layout the sentence said that `AUDIT_LOG` and `KRB_CCACHE` stay as they are. With a password a `KRB_CCACHE` line left in the file is switched off, and the sentence now names `AUDIT_LOG` only.
- **Setup wizard: "Enter it again" reads "Enter the answer again".** Among the choices after a check that failed, it stood next to "Enter the service account's password again" and did not say what was entered again.
- **Setup wizard: the steps that take a password were run against a cluster.** Signing in with a service account's user name and password (`BACKEND_AUTH=basic`) and the sign-in check at the directory were run against the cluster the rest was run against, with a password that is right and with one that is wrong. In 2.1.0 and 2.1.1 they had been run only against a stand-in for a cluster. A sign-in server (`CALLER_AUTH=oauth`) still has been. With a password, acting for a user was seen refused only, as the account had no proxy user settings: whether Ranger and Atlas let an account that signs in with a password act for a user has not been seen. [Authentication](docs/en/authentication.md) says so.

## 2.1.1 (2027-01-01)

Nothing to do when upgrading.

- **Setup wizard: Enter no longer changes Knox's address or `MCP_HOST`.** Going through the questions again on a server that was set up before, a Knox address written without a port was given `:8443`, and `MCP_HOST=::1` (or `localhost`) became `127.0.0.1`. Both now stay as the file has them. The wizard did mark these lines as changed in the list it shows before it writes.
- **Setup wizard: a ticket folder that cannot be made is said right after step 1.** It was said in step 7, after the questions in between.
- **A place the server cannot write in.** An audit log that cannot be opened for writing, and a home folder in which the ticket's folder cannot be made where `KRB_CCACHE` is not set, are named as settings to put right, when the server starts and in `--check`. The server did not start before either, but ended in a traceback. The wizard does not look at these: it may be run by another account than the server's.
- **`MCP_HOST=::1` is this machine only.** The server no longer warns that passwords cross the network in clear text when it listens on `::1` without TLS.
- **Docs.** The wizard's page says what the wizard does in five more places: the exit codes, where the password file goes outside the standard layout, a password file that is gone, when the wizard asks before a password goes out unencrypted, and what Enter does in step 7. "Connection check" says to run `--check` as the server's account: with `AUDIT_LOG` set, a check run by root leaves an audit log the server cannot write.

## 2.1.0 (2026-12-31)

Nothing to do when upgrading: the server and the settings file work as before.

- **Setup wizard.** `cloudera-mcp setup` asks for the settings in order, tries each answer against the cluster, and writes the settings file. It changes nothing on the cluster: what the cluster still lacks, such as the proxy user settings, is written out as a request for the cluster's administrator. The questions come in English and in Korean. See [Setup wizard](docs/en/install.md#setup). It was run against one cluster, which uses Kerberos. Signing in with a service account's user name and password (`BACKEND_AUTH=basic`), the sign-in check at the directory, and a sign-in server (`CALLER_AUTH=oauth`) were run only against a stand-in for a cluster.
- **A file the settings name that the server cannot get at.** A password file that is gone or cannot be read, and a keytab or a CA bundle in a folder the server's account may not enter, are named with the other settings to put right. The server did not start before either, but ended in a traceback.
- **`--check` keeps the end of a long answer.** An answer longer than 300 letters is shown with both of its ends, as the cause is at the end.

## 2.0.0 (2026-12-25)

### What to do when upgrading from 1.1

**1. Rename the settings.** If an old name is left, the server does not start and names the new one.

| 1.1 | 2.0 |
|---|---|
| `IMPALA_TIMEOUT` | `IMPALA_TIMEOUT_SECONDS` |
| `HTTP_TIMEOUT` | `HTTP_TIMEOUT_SECONDS` |
| `LDAP_TIMEOUT` | `LDAP_TIMEOUT_SECONDS` |
| `SERVICE_USER` | `BACKEND_USER` |
| `SERVICE_PASSWORD`, `SERVICE_PASSWORD_FILE` | `BACKEND_PASSWORD`, `BACKEND_PASSWORD_FILE` |
| `NOT_IN_NULL_GUARD` | `QUERY_NOT_IN_NULL_GUARD` |

**2. Move the result policies into a policy file.** The 8 settings below are no longer read. If one of them is left, the server does not start.
Write the values in the TOML file that `POLICY_FILE` points to. Start from [mcp/examples/policy.toml](mcp/examples/policy.toml).

`SMALL_COUNT_USERS`, `SMALL_COUNT_MIN`, `SMALL_COUNT_SCHEMA_FILE`, `RESULT_DISPLAY_MASKS`, `RESULT_MASKED_VALUE_PATTERNS`,
`RESULT_COLUMN_MASKS`, `RESULT_COLUMN_MASK_USERS`, `OWN_CUSTOMER_USERS`

- The rule that shows a user only the data of their own customers (`OWN_CUSTOMER_USERS`) has left the server. Write it as site policy code.
  An example is [mcp/examples/policies/own_customers.py](mcp/examples/policies/own_customers.py).

**3. Change the clients that call tools by name.**

| 1.1 | 2.0 |
|---|---|
| `atlas_search` | `atlas_search_entities` |
| The argument `request_user` of `ranger_search_access_audits` | `user` |
| The dates of `ranger_search_access_audits`, `MM/DD/YYYY` | `YYYY-MM-DD` |

**4. Put the server's files in their set places.** The paths in the example files and the service files follow this layout.

```
/opt/cloudera-mcp-chat/
├── app/  venv/     replaced on upgrade
├── conf/           ca-bundle.pem, mcp/(cloudera-mcp.env, policy.toml, policies/), chat/(cloudera-chat.env and others)
├── secrets/        keytab, TLS key, password files
├── data/           the web chat's conversation history
├── log/            the audit log
└── run/            the server's own Kerberos ticket
```

- The example settings have a new name and place: `mcp/deploy/cloudera-mcp.env.example`.

**5. Install the MCP server's packages again.** The MCP library went from 1.x to 2.x, which brings new packages (`mcp-types`, `httpx2` and others).
Make a new `venv` and install with `constraints.txt`. No setting needs changing because of this. Python stays at 3.11 or later.

### MCP server: new

- **MCP revision 2026-07-28**: the new revision, which answers request by request with no connection step and no session, is accepted. Clients of the revisions before it
  (up to 2025-11-25) are accepted at the same address as before. There is nothing to set. Claude Code 2.1.352 was seen to connect with the new revision.
- **Sign-in server (OAuth) authentication** `CALLER_AUTH=oauth`: accepts tokens issued by a company's sign-in server (OAuth 2.1, OpenID Connect).
  A client that knows only the server's address finds the sign-in server and signs in. Only tokens issued for this server are accepted (`aud` is checked),
  and the user of the token is turned into the cluster user (`OAUTH_USER_DOMAINS`, `OAUTH_USER_MAP_FILE`). There are 9 `OAUTH_*` settings.
  The sign-in server itself is not included. It has not yet been connected to a real sign-in server product, to Claude Desktop, or to a claude.ai connector.
- **Semantic Search (OpenSearch)**, 4 tools that read: `semantic_search_list_indices`, `semantic_search_describe_index`,
  `semantic_search_query_documents`, `semantic_search_count_documents`. They read through Knox, with the user's own permissions.
- **Impala**: `impala_get_table_details` (partitions, format, statistics, Iceberg history), `impala_explain_query` (the plan).
  With several coordinators, the server moves on to one that answers. The run-time limit is passed to Impala as well.
- **Ranger**: `ranger_get_user_roles`, `ranger_search_changes` (who changed a policy). The policy search and the access audit search take more conditions.
- **Atlas**: `atlas_get_entity_audit`, `atlas_get_glossary_term`. An entity and its lineage can be looked up by the table name.
- **Result policies**: written in one policy file, and a site can plug in policy code of its own.
- **Codes on notices and refusals**: `notices` of a result holds `{code, text}`, and a refusal ends with `refused[code]: sentence`. The sentences of the built-in policies can be changed in the policy file.
- **Audit log**: one line for every tool call and every refused sign-in (`AUDIT_LOG`). Results are not written.
- **Protective limits**: a call limit per user (`RATE_LIMIT_PER_MINUTE`), a limit on wrong passwords (`AUTH_FAILURE_LIMIT`), a restriction on the hosts answered to (`MCP_ALLOWED_HOSTS`).
- **Health endpoints** `/healthz` and `/readyz`, and the **connection check** `--check`, `--check-user`.
- **Checking as a user**: `mcp/examples/check_as_user.py`. It calls a running server with one person's account and checks the sign-in, the tools of each service, and the bridge.
- **Switching tools off**: by name or by pattern (`ranger_*`) in `DISABLED_TOOLS`.
- Every tool carries a read-only mark and a title.
- **Tool reference**: a document that gives, for every tool, its arguments and their descriptions, its result fields, an example call, and the notice and refusal codes ([English](docs/en/tools.md), [한국어](docs/ko/tools.md)). It is generated from the code (`mcp/docgen/tools.py`), and a test fails when it differs from the code.
- **Documentation**: the MCP server's manual is divided into pages by topic. It is in English (`docs/en/`) and in Korean (`docs/ko/`): installing and running, authentication, connecting clients, settings, Semantic Search, result policies, operations.
  It is the text of what was one file, `mcp/README.md`, moved; the content is the same. The documents at the top (`README`, `CHANGELOG`, `SECURITY`, `CONTRIBUTING`) are in English, with the Korean in `*.ko.md`.
- **License**: provided under the Apache License 2.0 (`LICENSE`, `NOTICE`). Both go into the installed package as well.
  Building from the source needs setuptools 77 or later (pip fetches it by itself).
- **Offline install bundle**: `mcp/deploy/make-bundle.sh` makes one file that holds the repository and the Python packages for one kind of server, and `mcp/deploy/install-bundle.sh` installs from it without a network. See [Installing without internet access](docs/en/install.md#offline).

### MCP server: fixed

- A write statement that begins like a query, such as `WITH ... INSERT`, passed the read-only check
- `--` and `/* */` inside a string were cut off as comments, which changed the statement
- A run-time limit reached while the results were being fetched was not reported as `query.timeout`
- A comment after a value in the settings file (`value   # note`) was read as part of the value. With the example file used as it was, the server did not start
- The LDAP check held other requests up
- The metadata document for sign-in (`/.well-known/oauth-protected-resource`) named the Knox token address as the sign-in server.
  The Knox token address is not an OAuth sign-in server. Now `authorization_servers` holds only `OAUTH_ISSUER`,
  and the Knox token address appears separately, as `knox_token_url`. The metadata address a 401 answer points to is `.../oauth-protected-resource/mcp`

### MCP server: changed behaviour

- The JSON text of a tool result comes on one line, without indentation. The content is the same. The sentences of refusals and errors are as they were.
- The indentation of the source was taken out of the tool descriptions given to clients. The words are the same.
- The version the server tells clients is this server's version (before, it was the MCP library's).
- The bridge (`cloudera-mcp-bridge`) sends one request for every call (before, three). If the remote server is an old version, it asks as before.
  When the server refuses the credentials, the status, such as `HTTP 401`, is reported as it is.

### MCP server: inside

- The MCP library was raised to 2.x (`mcp>=2.4,<3`). Installed on a server (Python 3.11, RHEL 8) with the versions in `constraints.txt`,
  the tests and calls to a real cluster were checked (2026-12-25).
- The code was divided into `auth/`, `clients/`, `sql/`, `policies/` and `tools/`. The behaviour is the same.
- The connections to Ranger and Atlas are kept between calls. No cookies are kept. The two services run a request that carries a session cookie
  as the user who opened that session, so a cookie left behind would run the next user's request with the earlier user's permissions.
- Site policy code imports only from `cloudera_mcp.policies`.
- The naming rules are kept by a test (`mcp/tests/test_naming.py`).

## 1.1.0 (2026-12-19)

The first version.
