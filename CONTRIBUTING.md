# Contributing

English | [한국어](CONTRIBUTING.ko.md)

Bug reports, questions and changes are welcome.

- A bug or a question: open an issue. Say which version it is, how the server is set up, and what you saw. Leave out passwords, tokens, real host names and real data.
- A security problem: not in an issue. See [SECURITY](SECURITY.md).
- A larger change (a new service, a new tool, a change to one of the promises below): open an issue first, so that the direction is agreed before the work is done.

## What every change keeps

| Rule | Meaning |
|---|---|
| The tools only read | No tool writes to the cluster: no data, no policies, no metadata |
| Every call runs as the caller | A tool asks the cluster as the signed-in user. Nothing is read with the server's own account and handed to a user |
| Nothing of one site in the code | No customer names, table names or business rules. What differs from site to site goes into settings, the policy file, or site policy code |
| No secrets and no real data | No passwords, tokens, keys, real host names or real rows: not in code, tests, examples or issues |
| Names follow the rules | "Naming rules and promises" in [mcp/README.md](mcp/README.md). `mcp/tests/test_naming.py` checks them |
| A promise changes only with the first number of the version | The names of settings, the tools with their arguments and result fields, the codes, the format of the policy file, the fields of the audit log, the commands, the folder layout. Such a change needs what-to-do-when-upgrading in the [CHANGELOG](CHANGELOG.md) |
| Only code you may contribute | Your own work, or code whose license allows releasing it under the Apache License 2.0. Say where anything you did not write comes from |

## Setting up and testing

```bash
python3 -m venv .venv && .venv/bin/pip install -e 'mcp[dev]'
cd mcp && ../.venv/bin/python -m pytest
```

Python 3.11 or later. The tests need no cluster: stand-ins take its place.

## When you change something

| What you changed | What else to do |
|---|---|
| A tool (a new one, or its arguments or result) | `arguments` and `returns` on the line that registers the tool, the Korean sentences in `mcp/docgen/tools.ko.toml`, an example call in `mcp/docgen/example_cluster.py`, then run `mcp/docgen/tools.py`. The steps are in "Generating the tool reference" of [mcp/README.md](mcp/README.md) |
| A setting (a new one, or a new name) | `mcp/deploy/cloudera-mcp.env.example`, which lists every setting the server reads, `ENV_KEYS` or `POLICY_KEYS` in `mcp/tests/conftest.py` (the names the tests clear before each test), and the page of the manual that explains the setting: [Settings](docs/en/configuration.md) explains or points to every one |
| A sentence shown to users, or a code | `mcp/src/cloudera_mcp/messages.py`, and what the code means in `mcp/docgen/tools.py` (English) and `mcp/docgen/tools.ko.toml` (Korean) |
| The manual | Both languages: `docs/en/` and `docs/ko/` hold the same pages. `mcp/tests/test_docs.py` checks that every link leads somewhere and that the two languages of a page have the same shape |
| Anything a user will notice | A line in the [CHANGELOG](CHANGELOG.md), in both languages |

- Do not edit `docs/en/tools.md` and `docs/ko/tools.md`. They are generated from the code.
- A change in what the server does comes with a test.

## Pull requests

- One subject to a pull request. Say what it changes and why, and how you checked it.
- All the tests must pass: `cd mcp && ../.venv/bin/python -m pytest`.
- A commit message is a subject line, an empty line, and then what changed as a list. English or Korean.

## License of contributions

This project is under the [Apache License 2.0](LICENSE). As section 5 of the license says, what you submit to be included is under the same license, with no other terms.
There is no separate contributor agreement to sign.
