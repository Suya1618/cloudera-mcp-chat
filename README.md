# cloudera-mcp-chat

English | [한국어](README.ko.md)

**cloudera-mcp** is an MCP server for Cloudera that many users share. An AI client (Claude Code, Claude Desktop, your own agent) connects to it and uses tools for Impala, Ranger, Atlas and Semantic Search.
Every call runs **with the permissions of the user who asked**: Ranger decides, user by user, what is allowed. Every tool only reads.

```
MCP client ──(the user's token or password)──▶ cloudera-mcp ──(proxy account + doAs=user)──▶ Impala / Ranger / Atlas
```

- **Who it is for**: sites that run a Cloudera cluster with Impala, Ranger and Atlas, and want AI clients to use it under each user's own permissions.
- **Tools**: 26, all of them read-only: `whoami`, 6 for Impala, 6 for Ranger, 9 for Atlas, 4 for Semantic Search. Each one is in the [tool reference](docs/en/tools.md), with an example.
- **Signing in**: a Knox token, an LDAP user name and password, or your company's sign-in server (OAuth).
- **What it needs**: Python 3.11 or later. Beside a cluster, a proxy account (a Kerberos keytab, or a service account).
- **Status**: version 2.1.1 (2027-01-01). It has been tested against one cluster (CDP 7.3.3). See the [CHANGELOG](CHANGELOG.md).
- **Language**: the manual is in English and Korean. The sentences the server shows to users (refusals, notices) are Korean by default; see [Result policies](docs/en/policies.md).

## Quick start

The tests need no cluster.

```bash
git clone https://github.com/Suya1618/cloudera-mcp-chat.git && cd cloudera-mcp-chat
python3 -m venv .venv && .venv/bin/pip install -e 'mcp[dev]'
cd mcp && ../.venv/bin/python -m pytest
```

- To start the server without a cluster and call it: [Trying it without a cluster](docs/en/install.md#try).
- To install it beside a cluster: [Installing and running](docs/en/install.md).
- To have the settings asked for, checked against the cluster and written for you: [Setup wizard](docs/en/install.md#setup) (`cloudera-mcp setup`).
- To connect Claude Code, Claude Desktop or your own program: [Connecting clients](docs/en/clients.md).
- Everything else is in [the manual](docs/en/README.md).

## What is in this repository

Programs for Cloudera, kept in one folder and installed separately.

| Folder | Program | Commands |
|---|---|---|
| [mcp/](mcp/README.md) | The MCP server. Runs tools for Impala, Ranger, Atlas and Semantic Search with the permissions of the user who asked | `cloudera-mcp`, `cloudera-mcp-bridge` |
| chat/ | The web chat. Connects to the MCP server by its address and answers with its tools. **Not published yet**: it comes here once it has been made general | `cloudera-chat` |

- The chat does not use the MCP server's code. Either one works installed alone.
- The two share one version number. What changed in each version, and what to do when upgrading, is in [CHANGELOG.md](CHANGELOG.md).
- `constraints.txt`: the package versions to install. Use it to install the same versions at every site. Where the versions come from is written at the top of the file.
- `docs/`: the documentation. The MCP server's manual is in [docs/en/](docs/en/README.md), by topic (installing and running, authentication, connecting clients, settings, result policies, operations).
  The MCP tool reference ([English](docs/en/tools.md), [한국어](docs/ko/tools.md)) is generated from the code.

## Folders

**This repository**

```
cloudera-mcp-chat/
├── README.md  CHANGELOG.md  SECURITY.md  CONTRIBUTING.md     English. Korean in *.ko.md
├── LICENSE  NOTICE  constraints.txt
├── docs/
│   ├── en/           the MCP server's manual and the tool reference, in English
│   └── ko/           the same pages, in Korean
├── mcp/
│   ├── deploy/       for a server: example settings, the service file, the offline bundle scripts
│   ├── docgen/       the script that makes documentation from the code, the Korean sentences, the made-up cluster for examples
│   ├── examples/     examples of a policy file and of site policy code
│   ├── src/cloudera_mcp/
│   └── tests/
└── chat/             the web chat (not published yet)
```

**The server**

```
/opt/cloudera-mcp-chat/
├── app/        the code you received                    replaced on upgrade
├── venv/       the Python environment                   replaced on upgrade
├── conf/       settings                                 kept, and backed up
│   ├── ca-bundle.pem       the cluster's certificate bundle (used by both)
│   ├── mcp/                cloudera-mcp.env, policy.toml, policies/
│   └── chat/               cloudera-chat.env, prompts, logo
├── secrets/    keytab, TLS key, password and token files    kept, and backed up
├── data/       the web chat's conversation history      kept, and backed up
├── log/        the audit log
└── run/        the MCP server's own Kerberos ticket     made again if deleted
```

- An upgrade replaces only `app` and `venv`.
- With only the MCP server installed, there is no `conf/chat` and no `data`.

**A customer's folder** (kept outside this repository)

```
cloudera-mcp-chat-<customer>/
├── versions.txt    the versions that customer runs
├── mcp/            copied as it is to conf/mcp/ on the server
└── chat/           copied as it is to conf/chat/ on the server
```

- This repository holds no customer names, customer tables or customer rules. What differs from customer to customer lives in settings, the policy file and site policy code.
- Keys and passwords do not go in a customer's folder either. They live only in `secrets/` on the server.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e 'mcp[dev]'
cd mcp && ../.venv/bin/python -m pytest
```

The naming rules are in "Naming rules and promises" of [mcp/README.md](mcp/README.md).

How to take part in changing the code is in [CONTRIBUTING](CONTRIBUTING.md); how to report a security problem is in [SECURITY](SECURITY.md).

## License

Provided under the [Apache License 2.0](LICENSE). The copyright notice is in [NOTICE](NOTICE).

- Copyright: Kolon Benit Co., Ltd., Dong-su Kwak
- This program is not an official Cloudera product. Cloudera is a trademark of Cloudera, Inc.
- The packages installed with it are under their own licenses.
