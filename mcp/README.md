# cloudera-mcp

English | [한국어](README.ko.md)

An MCP server for Cloudera that many users share. It offers tools for Impala, Ranger, Atlas and Semantic Search,
and runs every call **with the permissions of the user who asked**. Ranger decides, user by user, what is allowed. Every tool is read-only.

```
MCP client ──(Knox token, LDAP user name and password, or sign-in server token)──▶ cloudera-mcp ──(proxy account + doAs=user)──▶ Impala / Ranger / Atlas
```

- The user's credentials are not passed to Impala, Ranger or Atlas. The server checks who the user is, connects with its proxy account, and names the user with `doAs`.
- Only Semantic Search works differently: the credentials the user sent are forwarded to Knox. See [Semantic Search](../docs/en/semantic-search.md).
- A request that fails authentication ends with 401 before any tool runs.

## Documentation

The manual, from installing to operating, is in [docs/en/](../docs/en/README.md).

[Installing and running](../docs/en/install.md) ·
[Authentication](../docs/en/authentication.md) ·
[Connecting clients](../docs/en/clients.md) ·
[Settings](../docs/en/configuration.md) ·
[Semantic Search](../docs/en/semantic-search.md) ·
[Result policies](../docs/en/policies.md) ·
[Operations](../docs/en/operations.md) ·
[Tool reference](../docs/en/tools.md)

This file holds a summary of the tools, and what someone changing the code needs (the naming rules, development).

## Tools

The arguments, result fields, and notice and refusal codes of every tool are in the **tool reference**: [English](../docs/en/tools.md), [한국어](../docs/ko/tools.md).
The tool reference is generated from the code, so it is not edited by hand (see "Development" below). The table below is a summary at a glance.

| Tool | What it does |
|---|---|
| `whoami` | The current user and the services that are available |
| `impala_list_databases`, `impala_list_tables`, `impala_describe_table` | The databases, tables and columns the user can see |
| `impala_get_table_details` | Details of a table: partition columns, format, whether it is Iceberg, row count and size, properties. Optional: column statistics, the list of partitions, the Iceberg snapshot history |
| `impala_execute_query` | Runs one read-only SQL statement. The number of rows is limited by `QUERY_MAX_LIMIT` |
| `impala_explain_query` | Returns the plan of a statement without running it. Catches a wrong column or table name before the run |
| `ranger_list_services` | The list of Ranger services |
| `ranger_search_policies`, `ranger_get_policy` | Policy search (one service or all, narrowed by user, group, kind or tag, with the total count and paging) and the full text of a policy |
| `ranger_get_user_roles` | The Ranger roles a user has (by default, the caller) |
| `ranger_search_access_audits` | The access audit log: who accessed what, and whether it was allowed or denied (needs Ranger audit permission) |
| `ranger_search_changes` | The change history of Ranger: who made or changed a policy and when, with the old and the new value of every field (needs administrator or auditor permission) |
| `atlas_get_ontology` | Returns the descriptions of a database's tables and columns and the business glossary (concepts, measures, rules, expressions of time) as one document. Call it first, before NL2SQL |
| `atlas_search_entities`, `atlas_get_entity`, `atlas_get_lineage` | Catalog search, an entity, lineage. An entity and its lineage can be looked up by the table name alone |
| `atlas_get_entity_audit` | The change history of an entity: who attached a tag or changed an attribute, and when |
| `atlas_list_classifications`, `atlas_list_glossaries`, `atlas_list_glossary_terms` | Classifications and glossaries |
| `atlas_get_glossary_term` | The full definition of one term, its related terms, and the tables and columns linked to it |
| `semantic_search_list_indices`, `semantic_search_describe_index` | The list of Semantic Search indices, and the fields of one (vector fields are marked) |
| `semantic_search_query_documents` | Searches documents with an OpenSearch query (keyword `match`, semantic `neural`, mixed `hybrid`). The number of hits is limited by `SEMANTIC_SEARCH_MAX_HITS` |
| `semantic_search_count_documents` | The number of documents that match a query |

## Naming rules and promises

A new setting, tool or sentence follows the rules below. `tests/test_naming.py` checks that they are kept.

| What | Rule | Example |
|---|---|---|
| Service names | `impala`, `ranger`, `atlas`, `semantic_search`. The same name is used in settings, tools and files (Ranger and Atlas share one client file, `clients/rest.py`) | `IMPALA_HOSTS`, `impala_list_tables`, `clients/impala.py` |
| Settings | `SUBJECT_PROPERTY`. A time ends in `_SECONDS` | `LDAP_TIMEOUT_SECONDS` |
| Tools | `service_verb_object`, with one of the verbs `list`, `get`, `search`, `describe`, `execute`, `explain`, `query`, `count` (`whoami` is the one tool named otherwise). Arguments are `limit`, `offset`, `database`, `table`, `user`; a date is `YYYY-MM-DD` | `ranger_search_policies` |
| Notice and refusal codes | `area.what`. The area is `query`, `server`, or the name of a policy | `small_count.suppressed` |

The following are **promises** made to those who use the server. Changing one raises the first number of the version, and what to do when upgrading goes into the [CHANGELOG](../CHANGELOG.md).

- The names and meanings of settings
- The names of tools, their arguments, their result fields
- The notice and refusal codes
- The format of the policy file, and `cloudera_mcp.policies`, which site policy code uses
- The fields of the audit log
- The commands and their options (`cloudera-mcp`, `cloudera-mcp-bridge`, `--env-file`, `--check`, `--check-user`, `cloudera-mcp setup`, `--lang`)
- The folder layout of the server (`conf`, `secrets`, `log`, `run`)

The MCP server and the web chat share one version number. A new feature raises the middle number, a fix the last.

## Development

```bash
# once, in the folder above: python3 -m venv .venv && .venv/bin/pip install -e 'mcp[dev]'
cd mcp && ../.venv/bin/python -m pytest
```

Under `src/cloudera_mcp/` the code is divided like this.

```
server.py  settings.py  messages.py  errors.py     the entry point, the settings, the sentences for users, the kinds of error
audit.py  diagnose.py  bridge.py  ontology.py      the audit log, the connection check, the stdio bridge, the ontology document
auth/        sign-in (caller, knox, ldap, oauth, the signing keys in keys, context) and the server's own sign-in to the cluster (backend)
clients/     reaching the services: impala, rest (Ranger and Atlas), semantic_search
sql/         checking a statement (guard), the NOT IN correction (not_in)
policies/    result policies: base, small_count, masks
tools/       the tools: toolbox, impala, ranger, atlas, semantic_search
wizard/      `cloudera-mcp setup`: the questions (flow), their sentences (texts), the settings file (envfile), the cluster (cluster)
```

To add a service, make one file named after the service in `clients/` and one in `tools/`, add its settings to `settings.py`,
and register it in `server.py`, `tools/__init__.py` and `diagnose.py`. Write the settings in the example file as well, and let the setup wizard ask for them (`wizard/flow.py`).
Three lists name the services too: `SERVICES` in `docgen/tools.py`, `SERVICES` in `examples/check_as_user.py`, and the lists of service files in `tests/test_naming.py`.

### Generating the tool reference

The tool reference (`docs/en/tools.md`, `docs/ko/tools.md`) is generated from the code. Run the script after adding or changing a tool.

```bash
../.venv/bin/python docgen/tools.py            # writes both pages again
../.venv/bin/python docgen/tools.py --check    # writes nothing, and ends with 1 if the pages differ from the code
```

| What the reference shows | Where it comes from |
|---|---|
| The name of a tool, its arguments and their defaults | The name and the parameters of the tool's function |
| The description of an argument | `arguments` on the line that registers the tool. It appears in the documentation only, and is not sent to clients |
| The English description | The text above the function (its docstring). The same text an AI client reads |
| The result fields | `returns` on the line that registers the tool. Not sent to clients |
| The example (arguments and result) | What came back from running the tool's code against the made-up cluster `docgen/example_cluster.py` |
| The notice and refusal codes, and the sentences | `messages.py` |
| The Korean sentences | `docgen/tools.ko.toml` |

- Every argument needs a description. If one is missing, registering the tool stops and says which tool it is.
- Every tool, argument and result field needs a Korean sentence in `docgen/tools.ko.toml`: `[tools.<name>]` with `summary`, then `[tools.<name>.arguments]` and `[tools.<name>.returns]`. The script names what is missing. If you do not write Korean, put the English sentence there and say so in the pull request.
- The table under "Tools" in this file is kept by hand. Add the new tool's row there.
- Every tool needs an example. Write the arguments of the call in `CALLS` of `docgen/example_cluster.py`, and in the same file the answers to
  what the tool asks the cluster. Do not write the result: the script gets it by running the tool. So when a tool's result changes, its example changes with it.
- What the tests keep: that both pages agree with the code, that there is a Korean sentence for every tool, argument, result field and code,
  and that in any test whatever, a tool returning a field that is not in `returns` fails that test.
- The text above a function is read by the AI in every conversation. A longer one is that much more input for the AI, so write only what is needed to choose the tool and use it.
  The descriptions of arguments (`arguments`) and the result fields (`returns`) appear in the documentation only and do not go to the AI. Changing them does not change what the server does.

## License

The [Apache License 2.0](LICENSE). The copyright notice is in [NOTICE](NOTICE). This program is not an official Cloudera product.
The `LICENSE` in this folder is the same file as the one at the top of the repository, and it goes into the installed package.

## Web chat

The web chat is a separate program. It connects to this server by its address and is installed separately. It is not published yet.
