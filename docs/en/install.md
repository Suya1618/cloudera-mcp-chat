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
Instead of editing the values by hand, the [setup wizard](#setup) asks for them and writes the file.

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

- The file is written to `dist/` and named after what it is for, as in `cloudera-mcp-2.1.2-el8-x86_64-py311.tar.gz`. Its checksum is written beside it.
- A bundle fits one kind of server: the system family, the CPU and the Python version have to match. The script refuses to install on another Python or CPU.
- The packages are collected inside a container of that system (`--image`). The `kerberos` package is compiled there, so the server needs no compiler and no header packages.
- A bundle made for the RHEL 8 family also installs on the RHEL 9 family with the same Python (tried on AlmaLinux 8.10 and 9.9).
- Only images that have `dnf` (the RHEL family) are supported so far.
- What is not committed does not go into the bundle.
- `wheels/PACKAGES.txt` in the bundle lists every package inside, with its version and license.

**Installing from it.** The server needs the Python the bundle was made for (`python3.11`) and, for a cluster with Kerberos, `krb5-workstation`. It needs nothing else, and no network.

```bash
mkdir -p /opt/cloudera-mcp-chat && cd /opt/cloudera-mcp-chat
tar -xzf cloudera-mcp-2.1.2-el8-x86_64-py311.tar.gz
mv cloudera-mcp-2.1.2-el8-x86_64-py311 app
app/mcp/deploy/install-bundle.sh
```

- The script checks every file against the checksums packed with it, makes `venv`, installs the packages from `app/wheels`, and makes `conf/mcp`, `secrets`, `log` and `run`.
- If there is no settings file yet, it copies the example to `conf/mcp/cloudera-mcp.env`. A settings file that is there is left as it is. Fill it in by hand, or with the [setup wizard](#setup).
- It makes no account and registers no service. Go on with the [connection check](#check) and [running as a service](#service).
- `--no-kerberos` leaves the `kerberos` package out, for a cluster reached with `BACKEND_AUTH=basic`.
- To upgrade, stop the service, replace `app` with the newer bundle, and run the script again.

<a id="setup"></a>

## Setup wizard

`cloudera-mcp setup` asks for the settings in order, tries each answer against the cluster as soon as it has it, and writes the settings file.
The file is the one you would otherwise edit by hand, and the server reads it the same way. Nothing on the cluster is changed.

```bash
cd /opt/cloudera-mcp-chat
venv/bin/cloudera-mcp setup
```

| Step | What it asks | What it tries on the spot |
|---|---|---|
| 1 | How the server connects to the cluster: the keytab, or a service account and its password | A ticket from the keytab. The principal is read from the keytab |
| 2 | The cluster's CA certificates (the CA bundle) | That the file loads as a CA bundle |
| 3 | How users sign in: a Knox token, a user name and password, a sign-in server | Knox's signing keys, the directory, the sign-in server's keys. One sign-in at the directory, if you offer an account |
| 4 | The services: Impala, Ranger, Atlas, Semantic Search | Each service, as the server's own account |
| 5 | A user who will use the server | That Impala, Ranger and Atlas let the server act for that user |
| 6 | The port, whether clients on other machines connect, the TLS certificate. With a sign-in server, this server's address | That the certificate and its key belong together |
| 7 | Whether the audit log and the server's ticket go to `log` and `run` | |
| 8 | Whether to write the file | Everything once more, with the file as it was written |

- Before the first question the wizard lists what to have ready: the keytab of the server's account (or a service account and its password), the host names of the services in use, and the user name of one person who will use the server.
- Enter takes the answer shown in brackets, and a single `-` leaves a value empty. On a server that was set up before, the answers offered are what the file holds. A file the settings name that is gone, or that this account cannot read, is said and stays the answer offered: Enter asks again. The password file is the exception: when it is gone or cannot be read, that is said and the password is asked for again. Another path changes the setting, and `-` switches off what can be off: the CA bundle (the system's certificates are then used) and TLS. (`-` at the key of a certificate goes back to the certificate.) Only on a new site are the example file's own paths passed by without a word. There is no going back to an earlier question: go on, write the file in step 8, and run the wizard again. The settings written are then the ones offered.
- Only the lines of the settings it asks about are changed. Comments and settings somebody set by hand stay, and the file as it was is kept beside the new one (`cloudera-mcp.env.<date>-<time>.bak`). The settings file keeps its mode, group and owner, so whoever could read it still can; a new file is its owner's only. If the server would not start with the file, the wizard says so before it asks whether to write. Before it asks, it lists the settings it will write; on a server that was set up before, the lines that change are marked.
- A password is not shown as it is typed. The password of a service account (`BACKEND_AUTH=basic`) goes to `secrets/backend-password` (to `backend-password` beside the settings file, when that is outside the standard layout): a new file only its owner can read, and never one that everybody can read. A password offered for the sign-in at the directory is sent once, and not again if it is refused. When the address you give for Ranger or Atlas in step 4 is not https, the wizard asks before the service account's password goes there. `IMPALA_USE_SSL=false`, which switches off TLS to Impala, is not a setting the wizard asks about: where the file has it, the wizard follows it without a question.
- The server's own sign-in is not repeated once it is refused, as failed sign-ins lock an account where the directory counts them. Until one service has taken it, a service account's password goes to one address at a time, and after a refusal it is sent nowhere until you type it again. Once a service has taken it, the password is right: a refusal at another service is shown as that service not accepting the account. A keytab the realm refuses is not tried at every service.
- When the cluster does not take an answer, the wizard shows what answered and what that most likely means, and asks whether to answer again, keep the answer, or leave the service out.
- At Knox's address the wizard looks for the usual topologies (`homepage`, `kt-kerberos`, `cdp-proxy-token`) and says whether their signing keys are the same; when they are, any of them can be chosen.
- What the cluster still lacks is written out for the cluster's administrator with the names of this site filled in, and saved beside the settings file as `cluster-request.txt`. Most often it is the proxy user settings of "Preparing the cluster" above.
- After the administrator has done that, run the wizard again: it offers to only check. The settings file is then not written, and `cluster-request.txt` is replaced with the result of that check. Without a user name the result says that acting for users was not checked, and not that everything passed. The same is said of signing in to Semantic Search, which takes a user's own credentials: the wizard never checks it.
- Where the wizard cannot put what it writes, it says so and waits while you put that right from another terminal: the folder of the password file before the password is typed; the folders of the audit log and of the server's ticket file before the first question and right after step 1 respectively when the settings already name them, and in step 7 when they are set there. The wizard makes those folders when they are missing. Whether the server can write in a folder that is already there the wizard does not check: the server names an audit log it cannot write when it starts, and in `--check`.
- Step 7 asks when the settings file is in the standard layout and `AUDIT_LOG` is not in the settings, or the server signs in with Kerberos and `KRB_CCACHE` is not. It asks on a server that was set up before as well, and Enter puts them in `log` and `run`. Answer `n` to leave them out. On a server that was set up before, the list in step 8 marks them as new lines. With a settings file outside the standard layout, step 7 asks nothing.
- Stopping with Ctrl-C before the last question writes nothing.
- Run it as the account the server runs as (`sudo -u <account> venv/bin/cloudera-mcp setup`): the checks then also show that this account can read the keytab and the other files. Run by root on a settings file another account owns, the wizard goes on as that account. Run by root on a file root owns, it goes on as root and says that it cannot tell what the server's account can read.
- `--lang en` or `--lang ko` sets the language of the questions; without it the wizard asks. `--env-file` names another file to write.
- A path is written as you give it. A link is not followed, so a link that is kept pointing at the certificate or keytab in use can be given. An address written with its scheme (`ldap://host`, `https://host`) is kept as written; a host name alone gets the service's usual scheme and port. The settings file itself cannot be a link: name the file it points to.
- A check that went well is said in the language of the questions. What a service refused with is shown in the service's own words, which are English, with what it most likely means below it. Lines are folded to the width of the terminal, and to 100 columns at most; a path or an address is never broken. `cluster-request.txt` is 100 columns wide whatever the terminal, so the lines to copy from it stay whole. A longer answer is folded under what was asked.
- The exit code is 0 when everything answered, 1 when something is left to put right or you chose not to write in step 8, 2 when the server would not start with the file or the wizard stopped at something it could not read or write, and 130 when it was stopped with Ctrl-C.

The wizard asks for what a new site has to decide. The other settings (limits, the ontology document, result policies, most of the sign-in server's)
keep their defaults: for those, edit the file as [Settings](configuration.md) describes.

<a id="check"></a>

## Connection check

`--check` does not start the server. It asks every service named in the settings whether it answers, and reports one line for each.
It reads no data: it only asks each service "who do you see me as". If any line says `FAILED`, the exit code is 1.
A mistake in the settings themselves ends the run before that, with exit code 2 and a log line that starts with `configuration:`.
Run it as the account the server runs as (`sudo -u <account> venv/bin/cloudera-mcp --env-file conf/mcp/cloudera-mcp.env --check`): only then does it show what that account can read and write. With `AUDIT_LOG` set, `--check` looks whether the file can be written, and does not make it. Up to 2.1.1 it made the file: run by root, the file was root's, and the server, which could not write to it, did not start.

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
