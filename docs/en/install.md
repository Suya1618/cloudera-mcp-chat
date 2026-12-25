# Installing and running

[Documentation](README.md) | [한국어](../ko/install.md)

<a id="try"></a>

## Trying it without a cluster

To see the server start and to connect a client to it, no cluster is needed. The settings below name one service address that nothing answers on.
The tools are listed and `whoami` works; any other tool answers that the service could not be reached.

```bash
git clone https://github.com/Suya1618/cloudera-mcp-chat.git && cd cloudera-mcp-chat
python3 -m venv .venv && .venv/bin/pip install -e mcp
cat > local.env <<'END'
MCP_PORT=8770
CALLER_AUTH=none
DEV_USER=dev
BACKEND_AUTH=basic
BACKEND_USER=svc
BACKEND_PASSWORD=x
RANGER_URL=http://127.0.0.1:9
END
.venv/bin/cloudera-mcp --env-file local.env
```

In another terminal:

```bash
curl -s http://127.0.0.1:8770/healthz
curl -s -X POST http://127.0.0.1:8770/mcp -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
curl -s -X POST http://127.0.0.1:8770/mcp -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"whoami","arguments":{}}}'
```

- `CALLER_AUTH=none` runs every request as `DEV_USER`, with no sign-in. It is for a trial like this one only. The server listens on `127.0.0.1` unless `MCP_HOST` says otherwise.
- What each tool returns from a cluster is in the [tool reference](tools.md), with an example for every tool.
- To connect a client to it, see [Connecting clients](clients.md).

## Preparing the cluster

Ask the administrators of the cluster for three things first.

- **A proxy account**: a Kerberos principal of its own, with a keytab. The examples call it `mcpclient`. The server signs in with it, and names the user it acts for.
- **The certificate bundle of the cluster** (PEM), so that the server can check the certificates of Impala, Ranger, Atlas, Knox and LDAP.
- **Network access** from the server to the services: the Impala coordinators (port 28000), Ranger Admin (6182), Atlas (31443) and, where they are used, Knox (8443), LDAP (636) and the KDC (88). These are the usual ports of a Cloudera cluster with TLS; yours are in the addresses you write in the settings. Clients reach the server on port 8770.

The proxy account has to be registered with three services, so that it may act for users. Each service needs a restart after the change.

| Service | Cloudera Manager setting | Example |
|---|---|---|
| Impala | Proxy User Configuration (`authorized_proxy_user_config`) | `mcpclient=user1,user2` |
| Ranger | The safety valve for `ranger-admin-site.xml` of Ranger Admin | `ranger.proxyuser.mcpclient.hosts=*`, `ranger.proxyuser.mcpclient.groups=<groups>` |
| Atlas | The safety valve for `atlas-application.properties` of Atlas Server | `atlas.proxyuser.mcpclient.hosts=*`, `atlas.proxyuser.mcpclient.groups=<groups>` |

Do not use Impala's group form (`authorized_proxy_group_config`): when the Hadoop group mapping is `ShellBasedUnixGroupsMapping`,
Impala refuses to start.

Semantic Search needs more preparation. See [Semantic Search](semantic-search.md).

## Installing

Python 3.11 or later is required. For a cluster with Kerberos the server also runs `kinit`, so it needs the Kerberos client and an `/etc/krb5.conf` that knows the cluster's realm.
The `kerberos` package is built on the server, with a C compiler and the headers of Kerberos and of the Python you use (an [offline install bundle](#offline) brings it built).

| System | Packages |
|---|---|
| RHEL, Rocky Linux and the like | `krb5-workstation`, `gcc`, `krb5-devel`, `python3.11-devel` |
| Debian, Ubuntu | `krb5-user`, `gcc`, `libkrb5-dev`, `python3-dev` |

A cluster without Kerberos (`BACKEND_AUTH=basic`) needs none of these: install `app/mcp` without `[kerberos]`.

On the server, lay the files out as below. The paths in the example file and in the service file all follow this layout.

```
/opt/cloudera-mcp-chat/
├── app/        the code you received                  replaced on upgrade
├── venv/       the Python environment                 replaced on upgrade
├── conf/       settings                               kept, and backed up
│   ├── ca-bundle.pem       the cluster's certificate bundle
│   └── mcp/                cloudera-mcp.env, policy.toml, policies/
├── secrets/    keytab, TLS key, password files        kept, and backed up
├── log/        the audit log
└── run/        the server's own Kerberos ticket       made again if deleted
```

- An upgrade replaces only `app` and `venv`. `conf` and `secrets` are not touched.
- Site policy code goes in `conf/mcp/policies/`. Inside `app` it would be deleted by an upgrade.
- `app` is a copy of this repository: clone it there (`git clone https://github.com/Suya1618/cloudera-mcp-chat.git app`), or unpack an archive of a release. A server without internet access is installed from a bundle that brings the Python packages along: see [Installing without internet access](#offline).
- Put the keytab in `secrets/` and the certificate bundle at `conf/ca-bundle.pem`.
- In the example settings file `AUDIT_LOG` and `KRB_CCACHE` are commented out. Until they are set, the audit lines go to the server's log, and the ticket is kept under the home folder of the server's account (`~/.cloudera-mcp/`). Set both to use `log/` and `run/`.
- Installing the web chat as well adds `conf/chat/` and `data/`.

```bash
cd /opt/cloudera-mcp-chat
mkdir -p conf/mcp secrets log run && chmod 700 secrets
python3.11 -m venv venv
venv/bin/pip install -c app/constraints.txt 'app/mcp[kerberos]'
cp app/mcp/deploy/cloudera-mcp.env.example conf/mcp/cloudera-mcp.env    # edit the values, chmod 600
venv/bin/cloudera-mcp --env-file conf/mcp/cloudera-mcp.env --check      # check the settings and the connections
venv/bin/cloudera-mcp --env-file conf/mcp/cloudera-mcp.env
```

How to write the settings file is in [Settings](configuration.md); the ways to authenticate are in [Authentication](authentication.md).

<a id="offline"></a>

## Installing without internet access

A server that cannot reach the internet is installed from an **offline install bundle**: one file that holds this repository and, as wheel files, every Python package the server needs.
It is made on a machine that has Docker and internet access, and carried to the server.

**Making the bundle.**

```bash
git clone https://github.com/Suya1618/cloudera-mcp-chat.git && cd cloudera-mcp-chat
mcp/deploy/make-bundle.sh                                     # RHEL 8 family, x86_64, Python 3.11
mcp/deploy/make-bundle.sh --image almalinux:9 --python 3.12   # another system, another Python
```

- The file is written to `dist/` and named after what it is for, as in `cloudera-mcp-2.0.0-el8-x86_64-py311.tar.gz`. Its checksum is written beside it.
- A bundle fits one kind of server: the system family, the CPU and the Python version have to match. The script refuses to install on another Python or CPU.
- The packages are collected inside a container of that system (`--image`). The `kerberos` package is compiled there, so the server needs no compiler and no header packages.
- A bundle made for the RHEL 8 family also installs on the RHEL 9 family with the same Python (tried on AlmaLinux 8.10 and 9.9).
- Only images that have `dnf` (the RHEL family) are supported so far.
- What is not committed does not go into the bundle.
- `wheels/PACKAGES.txt` in the bundle lists every package inside, with its version and license.

**Installing from it.** The server needs the Python the bundle was made for (`python3.11`) and, for a cluster with Kerberos, `krb5-workstation`. It needs nothing else, and no network.

```bash
mkdir -p /opt/cloudera-mcp-chat && cd /opt/cloudera-mcp-chat
tar -xzf cloudera-mcp-2.0.0-el8-x86_64-py311.tar.gz
mv cloudera-mcp-2.0.0-el8-x86_64-py311 app
app/mcp/deploy/install-bundle.sh
```

- The script checks every file against the checksums packed with it, makes `venv`, installs the packages from `app/wheels`, and makes `conf/mcp`, `secrets`, `log` and `run`.
- If there is no settings file yet, it copies the example to `conf/mcp/cloudera-mcp.env`. A settings file that is there is left as it is.
- It makes no account and registers no service. Go on with the [connection check](#check) and [running as a service](#service).
- `--no-kerberos` leaves the `kerberos` package out, for a cluster reached with `BACKEND_AUTH=basic`.
- To upgrade, stop the service, replace `app` with the newer bundle, and run the script again.

<a id="check"></a>

## Connection check

`--check` does not start the server. It asks every service named in the settings whether it answers, and reports one line for each.
It reads no data: it only asks each service "who do you see me as". If any line says `FAILED`, the exit code is 1.
A mistake in the settings themselves ends the run before that, with exit code 2 and a log line that starts with `configuration:`.

```
ok      Kerberos                    ticket for mcpclient@EXAMPLE.COM from /opt/cloudera-mcp-chat/secrets/mcpclient.keytab
ok      Knox signing keys           key ids: 3f8a...
ok      LDAP                        ldaps://ipa.example.com:636 answers
ok      Impala impala1.example.com:28000  answers for analyst, runs as analyst (impalad version 4.5.0)
FAILED  Ranger ranger.example.com:6182    Ranger ran the request as 'mcpclient', not as analyst: it does not honour doAs from this server
ok      Atlas atlas.example.com:31443     answers for analyst, runs as analyst (2.4.0)
check FAILED
```

| Run | What it checks |
|---|---|
| `--check` | The settings, the keytab, the Knox signing keys, the LDAP connection, the sign-in server's signing keys, and that Impala (every coordinator), Ranger and Atlas answer **the server's own account** |
| `--check --check-user <user>` | In addition, that the three services let the server **act for that user** (the proxy user settings). On a new cluster this is the setting most often missing |

- Semantic Search opens only with a user's own credentials, so the check only confirms that Knox has its address.
- It can be run beside a running server. The check uses a ticket file of its own.

<a id="check-as-user"></a>

## Checking as a user

`--check` looks at the server's side. [mcp/examples/check_as_user.py](../../mcp/examples/check_as_user.py) calls a running server
with one user's account, and sees what a client really meets. Run it with the Python the server is installed in.

```bash
cd /opt/cloudera-mcp-chat
venv/bin/python app/mcp/examples/check_as_user.py https://<host>:8770/mcp --env-file conf/mcp/cloudera-mcp.env
```

| Run | What it checks |
|---|---|
| No option | Asks for a user name and password and signs in, connects with both MCP revisions, the tools of each service, that a write statement is refused, the bridge (user name and password). Then gets a Kerberos ticket with the same password and checks the bridge (Kerberos) |
| `--knox-token` | Asks for a Knox token and checks the same things, without the Kerberos step |
| `--ticket-cache <file>` | Checks only the bridge (Kerberos), with a Kerberos ticket you already have. Asks for no password |
| `--no-kerberos` | Skips the step that gets a ticket with the password |
| `--only <services>` | Checks only the tools of those services. Separated by commas: `impala`, `ranger`, `atlas`, `semantic_search` |
| `--knox-token-url <address>` | The address where a Kerberos ticket gets a Knox token, when it is not read from `--env-file` |
| `--ca-bundle <file>` | The certificates to trust (PEM), when they are not read from `--env-file` |

- It only reads. It prints counts and names, and never rows, passwords or tokens.
- If the server refuses the sign-in, it ends without trying again. The password goes to the KDC only after the server has accepted it.
- `--env-file` is used only to read the Knox token address (`KNOX_TOKEN_URL`) and the certificate bundle (`CA_BUNDLE`).
- The script prints its lines, and its `--help`, in Korean. `거절` (refused) is something that service does not allow that account, for example Ranger's administrator APIs. If there is a `실패` (failed), the exit code is 1.

<a id="service"></a>

## Running as a service, and remote access

The service file [mcp/deploy/cloudera-mcp.service](../../mcp/deploy/cloudera-mcp.service) runs the server under systemd as the account `mcpclient`, which must own `conf`, `secrets`, `log` and `run`.
As root (leave out `useradd` if the account exists already):

```bash
useradd --system --home-dir /opt/cloudera-mcp-chat --shell /sbin/nologin mcpclient
cd /opt/cloudera-mcp-chat && chown -R mcpclient:mcpclient conf secrets log run
cp app/mcp/deploy/cloudera-mcp.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now cloudera-mcp
journalctl -u cloudera-mcp -f
```

The last line shows the server's log.

To accept remote clients, set `MCP_HOST=0.0.0.0` and `MCP_TLS_CERT`/`MCP_TLS_KEY`.
With LDAP authentication the password travels with every request, so do not open the server to other machines without TLS.

## Upgrading

Stop the service, replace `app` with the new code, make `venv` again with the two `venv` lines of "Installing", run `--check`, and start the service. Leave `conf` and `secrets` as they are. With an offline bundle, replace `app` and run `app/mcp/deploy/install-bundle.sh` again instead. What to do for each version is in the [CHANGELOG](../../CHANGELOG.md).

**Coming from 1.1**: the 8 settings `SMALL_COUNT_*`, `OWN_CUSTOMER_USERS` and `RESULT_*` are no longer read. If one of them is left,
the server does not start and says which. Move the values into the policy file, then delete them from the settings. The settings and tools
that were renamed are in the [CHANGELOG](../../CHANGELOG.md).
