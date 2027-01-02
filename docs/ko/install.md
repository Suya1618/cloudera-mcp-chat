# 설치와 실행

[문서 안내](README.md) | [English](../en/install.md)

<a id="try"></a>

## 클러스터 없이 띄워 보기

서버가 뜨는 것을 보고 클라이언트를 붙여 보는 데는 클러스터가 필요 없습니다. 아래 설정은 아무것도 응답하지 않는 서비스 주소를 하나 적습니다.
도구 목록이 나오고 `whoami`가 동작합니다. 다른 도구는 서비스에 닿지 못했다고 답합니다.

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

다른 터미널에서:

```bash
curl -s http://127.0.0.1:8770/healthz
curl -s -X POST http://127.0.0.1:8770/mcp -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
curl -s -X POST http://127.0.0.1:8770/mcp -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"whoami","arguments":{}}}'
```

- `CALLER_AUTH=none`은 로그인 없이 모든 요청을 `DEV_USER`로 실행합니다. 이렇게 띄워 볼 때만 씁니다. `MCP_HOST`를 바꾸지 않으면 서버는 `127.0.0.1`에서만 받습니다.
- 클러스터에서 도구마다 무엇을 돌려주는지는 [도구 명세](tools.md)에 도구별 예시와 함께 있습니다.
- 클라이언트를 붙이는 방법은 [클라이언트 연결](clients.md)에 있습니다.

## 클러스터 준비

먼저 클러스터 관리자에게 세 가지를 받습니다.

- **프록시 계정**: 전용 Kerberos principal과 그 keytab입니다. 예시에서는 `mcpclient`라고 부릅니다. 서버는 이 계정으로 접속하고, 대리할 사용자를 알려 줍니다.
- **클러스터의 인증서 묶음** (PEM): 서버가 Impala, Ranger, Atlas, Knox, LDAP의 인증서를 확인하는 데 씁니다.
- **네트워크 접근**: 서버에서 각 서비스로 가는 길입니다. Impala 코디네이터(포트 28000), Ranger Admin(6182), Atlas(31443), 그리고 쓰는 경우 Knox(8443), LDAP(636), KDC(88)입니다. TLS를 쓰는 Cloudera 클러스터의 일반적인 포트이고, 실제 포트는 설정에 적는 주소에 있습니다. 클라이언트는 포트 8770으로 서버에 접속합니다.

프록시 계정이 사용자를 대리할 수 있도록 세 서비스에 등록해야 합니다. 변경 후 각 서비스 재시작이 필요합니다.

| 서비스 | Cloudera Manager 설정 | 예 |
|---|---|---|
| Impala | Proxy User Configuration (`authorized_proxy_user_config`) | `mcpclient=user1,user2` |
| Ranger | Ranger Admin의 `ranger-admin-site.xml` 안전 밸브 | `ranger.proxyuser.mcpclient.hosts=*`, `ranger.proxyuser.mcpclient.groups=<그룹>` |
| Atlas | Atlas Server의 `atlas-application.properties` 안전 밸브 | `atlas.proxyuser.mcpclient.hosts=*`, `atlas.proxyuser.mcpclient.groups=<그룹>` |

Impala의 그룹 방식(`authorized_proxy_group_config`)은 Hadoop 그룹 매핑이 `ShellBasedUnixGroupsMapping`이면
Impala가 시작을 거부하므로 쓰지 마세요.

Semantic Search를 쓰려면 준비가 더 있습니다. [Semantic Search](semantic-search.md)를 보세요.

## 설치

Python 3.11 이상이 필요합니다. Kerberos를 쓰는 클러스터에서는 서버가 `kinit`도 실행하므로, Kerberos 클라이언트와 클러스터의 realm이 적힌 `/etc/krb5.conf`가 있어야 합니다.
`kerberos` 패키지는 서버에서 빌드됩니다. C 컴파일러와, Kerberos 및 쓰는 Python의 헤더가 필요합니다([오프라인 설치 묶음](#offline)에는 빌드된 것이 들어 있습니다).

| 시스템 | 패키지 |
|---|---|
| RHEL, Rocky Linux 계열 | `krb5-workstation`, `gcc`, `krb5-devel`, `python3.11-devel` |
| Debian, Ubuntu | `krb5-user`, `gcc`, `libkrb5-dev`, `python3-dev` |

Kerberos가 없는 클러스터(`BACKEND_AUTH=basic`)에서는 모두 필요 없습니다. `app/mcp`를 `[kerberos]` 없이 설치합니다.

서버에는 아래 모양으로 둡니다. 예시 파일과 서비스 파일의 경로가 모두 이 모양을 따릅니다.

```
/opt/cloudera-mcp-chat/
├── app/        받은 코드                              업그레이드 때 교체
├── venv/       실행 환경                              업그레이드 때 교체
├── conf/       설정                                   그대로 두고 백업
│   ├── ca-bundle.pem       클러스터 인증서 묶음
│   └── mcp/                cloudera-mcp.env, policy.toml, policies/
├── secrets/    keytab, TLS 키, 비밀번호 파일          그대로 두고 백업
├── log/        감사 로그
└── run/        서버 자신의 Kerberos 티켓              지워져도 다시 생김
```

- 업그레이드는 `app`과 `venv`만 바꿉니다. `conf`와 `secrets`는 손대지 않습니다.
- 사이트 전용 정책 코드는 `conf/mcp/policies/`에 둡니다. `app` 안에 두면 업그레이드할 때 지워집니다.
- `app`은 이 저장소의 사본입니다. 그 자리에 받거나(`git clone https://github.com/Suya1618/cloudera-mcp-chat.git app`) 릴리스 묶음을 풉니다. 인터넷이 안 되는 서버는 Python 패키지까지 담은 묶음으로 설치합니다. [인터넷이 안 되는 서버에 설치](#offline)를 보세요.
- keytab은 `secrets/`에, 인증서 묶음은 `conf/ca-bundle.pem`에 둡니다.
- 예시 설정 파일에서 `AUDIT_LOG`와 `KRB_CCACHE`는 주석으로 되어 있습니다. 설정하기 전에는 감사 줄이 서버 로그로 가고, 티켓은 서버 계정의 홈 폴더 아래(`~/.cloudera-mcp/`)에 놓입니다. `log/`와 `run/`을 쓰려면 둘 다 설정합니다.
- 웹 채팅을 같이 설치하면 `conf/chat/`과 `data/`가 더 생깁니다.

```bash
cd /opt/cloudera-mcp-chat
mkdir -p conf/mcp secrets log run && chmod 700 secrets
python3.11 -m venv venv
venv/bin/pip install -c app/constraints.txt 'app/mcp[kerberos]'
cp app/mcp/deploy/cloudera-mcp.env.example conf/mcp/cloudera-mcp.env    # 값 수정, chmod 600
venv/bin/cloudera-mcp --env-file conf/mcp/cloudera-mcp.env --check      # 설정과 접속 점검
venv/bin/cloudera-mcp --env-file conf/mcp/cloudera-mcp.env
```

설정 파일을 쓰는 법은 [설정](configuration.md)에, 인증 방식은 [인증](authentication.md)에 있습니다.
값을 손으로 고치는 대신 [설정 위저드](#setup)가 물어서 파일을 써 줍니다.

<a id="offline"></a>

## 인터넷이 안 되는 서버에 설치

인터넷에 닿지 못하는 서버는 **오프라인 설치 묶음**으로 설치합니다. 이 저장소와, 서버에 필요한 Python 패키지 전부를 휠 파일로 담은 파일 하나입니다.
Docker와 인터넷이 되는 장비에서 만들어 서버로 가져갑니다.

**묶음 만들기.**

```bash
git clone https://github.com/Suya1618/cloudera-mcp-chat.git && cd cloudera-mcp-chat
mcp/deploy/make-bundle.sh                                     # RHEL 8 계열, x86_64, Python 3.11
mcp/deploy/make-bundle.sh --image almalinux:9 --python 3.12   # 다른 시스템, 다른 Python
```

- 파일은 `dist/`에 생기고, `cloudera-mcp-2.1.2-el8-x86_64-py311.tar.gz`처럼 무엇을 위한 것인지가 이름에 들어갑니다. 체크섬 파일이 옆에 생깁니다.
- 묶음 하나는 한 종류의 서버에 맞습니다. 시스템 계열, CPU, Python 버전이 같아야 합니다. Python이나 CPU가 다르면 스크립트가 설치를 거절합니다.
- 패키지는 그 시스템의 컨테이너(`--image`) 안에서 모읍니다. `kerberos` 패키지를 거기서 컴파일하므로 서버에는 컴파일러와 헤더 패키지가 필요 없습니다.
- RHEL 8 계열용으로 만든 묶음은 Python이 같으면 RHEL 9 계열에도 설치됩니다(AlmaLinux 8.10과 9.9에서 해 봄).
- 지금은 `dnf`가 있는 이미지(RHEL 계열)만 됩니다.
- 기록(commit)하지 않은 것은 묶음에 들어가지 않습니다.
- 묶음 안의 `wheels/PACKAGES.txt`에 들어 있는 패키지와 버전, 라이선스가 모두 적혀 있습니다.

**묶음으로 설치하기.** 서버에는 묶음을 만든 Python(`python3.11`)과, Kerberos를 쓰는 클러스터라면 `krb5-workstation`이 있어야 합니다. 그 밖에는 필요 없고, 네트워크도 쓰지 않습니다.

```bash
mkdir -p /opt/cloudera-mcp-chat && cd /opt/cloudera-mcp-chat
tar -xzf cloudera-mcp-2.1.2-el8-x86_64-py311.tar.gz
mv cloudera-mcp-2.1.2-el8-x86_64-py311 app
app/mcp/deploy/install-bundle.sh
```

- 스크립트는 모든 파일을 함께 담긴 체크섬과 견주고, `venv`를 만들고, `app/wheels`에서 패키지를 설치하고, `conf/mcp`, `secrets`, `log`, `run`을 만듭니다.
- 설정 파일이 아직 없으면 예시를 `conf/mcp/cloudera-mcp.env`로 복사합니다. 이미 있는 설정 파일은 그대로 둡니다. 손으로 채우거나 [설정 위저드](#setup)로 채웁니다.
- 계정을 만들거나 서비스를 등록하지는 않습니다. [접속 점검](#check)과 [상시 실행](#service)으로 이어 가세요.
- `--no-kerberos`는 `kerberos` 패키지를 빼고 설치합니다. `BACKEND_AUTH=basic`으로 붙는 클러스터에 씁니다.
- 업그레이드는 서비스를 멈추고, `app`을 새 묶음으로 바꾸고, 스크립트를 다시 실행합니다.

<a id="setup"></a>

## 설정 위저드

`cloudera-mcp setup`은 설정을 순서대로 묻고, 답을 받은 자리에서 클러스터에 확인한 뒤 설정 파일을 씁니다.
손으로 고치던 그 파일이고, 서버가 읽는 방법도 같습니다. 클러스터는 바꾸지 않습니다.

```bash
cd /opt/cloudera-mcp-chat
venv/bin/cloudera-mcp setup
```

| 단계 | 묻는 것 | 그 자리에서 확인하는 것 |
|---|---|---|
| 1 | 서버가 클러스터에 접속하는 방법: keytab, 또는 서비스 계정과 비밀번호 | keytab으로 티켓 받기. principal은 keytab에서 읽습니다 |
| 2 | 클러스터의 CA 인증서 묶음 | 파일이 CA 인증서 묶음으로 읽히는지 |
| 3 | 사용자의 로그인 방식: Knox 토큰, 아이디와 비밀번호, 로그인 서버 | Knox의 서명 키, 디렉터리, 로그인 서버의 키. 계정을 하나 주면 디렉터리에 한 번 로그인해 봅니다 |
| 4 | 서비스: Impala, Ranger, Atlas, Semantic Search | 서비스마다 서버 자신의 계정으로 |
| 5 | 서버를 쓸 사용자 한 명 | Impala, Ranger, Atlas가 서버에게 그 사용자를 대신하도록 허용하는지 |
| 6 | 포트, 다른 장비의 클라이언트가 접속하는지, TLS 인증서. 로그인 서버를 쓰면 이 서버의 주소 | 인증서와 키가 짝인지 |
| 7 | 감사 로그와 서버의 티켓을 `log`와 `run`에 둘지 | |
| 8 | 파일을 쓸지 | 쓴 파일로 전부 한 번 더 |

- 첫 질문 전에 준비할 것을 알려 줍니다. 서버 계정의 keytab(또는 서비스 계정과 비밀번호), 쓰는 서비스의 호스트 이름, 이 서버를 쓸 사용자의 아이디 하나입니다.
- Enter는 괄호 안에 보이는 답을 쓰고, `-` 하나는 값을 비웁니다. 전에 설정한 서버에서는 지금 파일의 값이 답으로 나옵니다. 설정에 적힌 파일이 없거나 이 계정이 읽을 수 없으면 그렇다고 알리고 그 경로를 답으로 그대로 둡니다. Enter를 누르면 다시 묻습니다. 비밀번호 파일만 다릅니다. 없거나 읽을 수 없으면 알리고 비밀번호를 다시 받습니다. 다른 경로를 넣으면 설정이 바뀌고, `-`는 끌 수 있는 것을 끕니다. CA 묶음(시스템 인증서를 씀)과 TLS입니다. (인증서의 키에서 `-`를 넣으면 인증서 질문으로 돌아갑니다.) 예시 파일에 적혀 있던 경로는 새 사이트에서만 말없이 지나갑니다. 지나간 질문으로 돌아갈 수는 없습니다. 8단계까지 가서 파일을 쓴 뒤 위저드를 다시 실행하세요. 그때는 쓴 설정이 기본값으로 나옵니다.
- 묻는 설정의 줄만 고칩니다. 주석과 손으로 넣은 설정은 그대로 두고, 전의 파일은 새 파일 옆에 남깁니다(`cloudera-mcp.env.<date>-<time>.bak`). 설정 파일의 권한, 그룹, 주인은 그대로 두므로 읽던 계정은 계속 읽을 수 있습니다. 새로 만드는 파일은 주인만 읽습니다. 그 파일로 서버가 시작하지 못하면 쓸지 묻기 전에 알립니다. 묻기 전에 쓸 설정을 보여 주고, 전에 설정한 서버에서는 바뀌는 줄에 표시를 붙입니다.
- 비밀번호는 입력할 때 화면에 보이지 않습니다. 서비스 계정(`BACKEND_AUTH=basic`)의 비밀번호는 `secrets/backend-password`에 씁니다(설정 파일이 표준 배치 밖에 있으면 설정 파일 옆의 `backend-password`). 새로 만들면 주인만 읽는 파일이고, 모두가 읽을 수 있는 파일로는 두지 않습니다. 디렉터리 로그인 확인에 준 비밀번호는 한 번만 보내고, 거절되면 다시 보내지 않습니다. 4단계에서 Ranger나 Atlas의 주소를 https가 아닌 것으로 답하면, 서비스 계정의 비밀번호를 그 주소로 보내기 전에 먼저 묻습니다. Impala의 TLS를 끄는 설정(`IMPALA_USE_SSL=false`)은 위저드가 묻는 설정이 아닙니다. 파일에 적혀 있으면 묻지 않고 그대로 따릅니다.
- 서버 계정의 로그인은 거절되면 되풀이하지 않습니다. 디렉터리가 실패한 로그인을 세는 곳에서는 계정이 잠기기 때문입니다. 서비스 계정의 비밀번호는 한 서비스가 받아들일 때까지 주소 하나씩에만 보내고, 거절되면 다시 입력할 때까지 어디에도 보내지 않습니다. 한 서비스가 받아들인 뒤에는 비밀번호가 맞는 것이므로, 다른 서비스의 거절은 그 서비스가 계정을 받지 않는 것으로 보여 줍니다. realm이 받아 주지 않은 keytab으로 서비스마다 다시 시도하지 않습니다.
- 클러스터가 답을 받아 주지 않으면 받은 답과 가능한 원인을 보여 주고, 다시 답할지, 그대로 둘지, 그 서비스를 뺄지 묻습니다.
- Knox 주소에서는 흔한 토폴로지(`homepage`, `kt-kerberos`, `cdp-proxy-token`)를 찾아보고 서명 키가 같은지 알려 줍니다. 같으면 어느 것을 골라도 됩니다.
- 클러스터에 빠진 것은 이 사이트의 이름으로 채워 클러스터 담당자에게 줄 요청서로 적고, 설정 파일 옆에 `cluster-request.txt`로 남깁니다. 가장 흔한 것은 위 "클러스터 준비"의 프록시 사용자 설정입니다.
- 담당자가 작업을 마친 뒤 위저드를 다시 실행하면 확인만 할지 묻습니다. 그때는 설정 파일을 쓰지 않고, `cluster-request.txt`는 그 확인의 결과로 바꿉니다. 아이디를 넣지 않았으면 모두 통과했다고 하지 않고, 사용자 대리는 확인하지 않았다고 적습니다. Semantic Search 로그인도 같습니다. 사용자 본인의 로그인 정보가 필요해서 위저드는 확인하지 않습니다.
- 위저드가 쓸 것을 둘 수 없는 곳은 알리고, 다른 터미널에서 고칠 때까지 기다립니다. 비밀번호 파일의 폴더는 비밀번호를 받기 전에 봅니다. 감사 로그와 서버 티켓 파일의 폴더는, 설정에 이미 적혀 있으면 각각 첫 질문 전과 1단계 바로 뒤에 보고, 7단계에서 새로 정하면 그때 봅니다. 이 폴더들은 없으면 위저드가 만듭니다. 이미 있는 폴더에 서버가 쓸 수 있는지는 위저드가 확인하지 않습니다. 감사 로그를 쓸 수 없으면 서버가 시작할 때와 `--check`에서 그 파일을 알려 줍니다.
- 7단계는 설정 파일이 표준 배치에 있고 `AUDIT_LOG`가 설정에 없거나 Kerberos로 접속하는데 `KRB_CCACHE`가 없을 때 묻습니다. 전에 설정한 서버에서도 묻고, Enter는 `log`와 `run`에 두는 쪽입니다. 쓰지 않으려면 `n`으로 답하세요. 전에 설정한 서버에서는 8단계의 목록에 새로 쓰는 줄로 표시됩니다. 표준 배치 밖의 설정 파일에서는 7단계가 묻지 않습니다.
- 마지막 질문 전에 Ctrl-C로 멈추면 아무것도 쓰지 않습니다.
- 서버 실행 계정으로 실행하세요(`sudo -u <account> venv/bin/cloudera-mcp setup`). 그러면 그 계정이 keytab과 다른 파일을 읽을 수 있는지도 확인됩니다. root로 실행했는데 설정 파일의 주인이 다른 계정이면 그 계정으로 바꿔 진행합니다. root가 주인인 파일에 root로 실행하면 root로 진행하고, 서버 실행 계정이 무엇을 읽을 수 있는지는 알 수 없다고 알립니다.
- `--lang en`이나 `--lang ko`로 질문의 언어를 정합니다. 없으면 위저드가 묻습니다. `--env-file`은 다른 파일에 쓸 때 씁니다.
- 경로는 적어 준 그대로 씁니다. 링크를 따라가지 않으므로, 쓰고 있는 인증서나 keytab을 가리키도록 관리하는 링크를 그대로 적을 수 있습니다. 주소를 `ldap://host`, `https://host`처럼 앞부분까지 적으면 적은 그대로 두고, 호스트 이름만 적으면 그 서비스의 기본 방식과 포트를 붙입니다. 설정 파일 자체는 링크일 수 없습니다. 링크가 가리키는 파일을 적어 주세요.
- 확인이 잘 된 줄은 질문의 언어로 나옵니다. 서비스가 거절한 답은 서비스가 말한 그대로(영어) 보여 주고, 가능한 원인을 그 아래에 적습니다. 줄은 터미널의 폭에 맞춰 접고, 넓은 터미널에서도 100칸에서 접습니다. 경로와 주소는 끊지 않습니다. `cluster-request.txt`는 터미널의 폭과 상관없이 100칸이어서, 복사할 줄이 끊기지 않습니다. 긴 답은 확인한 것 아래에 접어 보여 줍니다.
- 종료 코드는 모두 응답했으면 0, 고칠 것이 남았거나 8단계에서 쓰지 않기로 했으면 1, 그 파일로 서버가 시작하지 못하거나 위저드가 읽고 쓸 수 없는 것이 있어 멈췄으면 2, Ctrl-C로 멈췄으면 130입니다.

위저드는 새 사이트가 정해야 하는 것을 묻습니다. 그 밖의 설정(한도, 온톨로지 문서, 결과 정책, 로그인 서버의 나머지 설정)은
기본값으로 둡니다. 바꾸려면 [설정](configuration.md)을 보고 파일을 고치세요.

<a id="check"></a>

## 접속 점검

`--check`는 서버를 띄우지 않고, 설정에 적힌 서비스마다 응답하는지 물어본 뒤 한 줄씩 알려 줍니다.
자료는 읽지 않고, 각 서비스에 "지금 누구로 보이는지"만 묻습니다. 하나라도 `FAILED`면 종료 코드가 1입니다.
설정 자체가 틀렸으면 그 전에 끝나며, 종료 코드는 2이고 `configuration:`으로 시작하는 로그 줄이 나옵니다.
서버 실행 계정으로 돌리세요(`sudo -u <account> venv/bin/cloudera-mcp --env-file conf/mcp/cloudera-mcp.env --check`). 그래야 그 계정이 읽고 쓸 수 있는지까지 확인됩니다. `AUDIT_LOG`가 설정되어 있으면 `--check`는 그 파일에 쓸 수 있는지만 보고, 파일을 만들지 않습니다. 2.1.1까지는 파일을 만들었습니다. root로 돌리면 그 파일이 root의 것이 되어, 서버가 쓰지 못하고 시작하지 않았습니다.

```
ok      Kerberos                    ticket for mcpclient@EXAMPLE.COM from /opt/cloudera-mcp-chat/secrets/mcpclient.keytab
ok      Knox signing keys           key ids: 3f8a...
ok      LDAP                        ldaps://ipa.example.com:636 answers
ok      Impala impala1.example.com:28000  answers for analyst, runs as analyst (impalad version 4.5.0)
FAILED  Ranger ranger.example.com:6182    Ranger ran the request as 'mcpclient', not as analyst: it does not honour doAs from this server
ok      Atlas atlas.example.com:31443     answers for analyst, runs as analyst (2.4.0)
check FAILED
```

| 실행 | 확인하는 것 |
|---|---|
| `--check` | 설정, keytab, Knox 서명 키, LDAP 연결, 로그인 서버 서명 키, 그리고 Impala(코디네이터마다)·Ranger·Atlas가 **서버 자신의 계정**에 응답하는지 |
| `--check --check-user <아이디>` | 위에 더해, 세 서비스가 서버에게 **그 사용자를 대신하도록** 허용하는지 (프록시 사용자 설정). 새 클러스터에서 가장 자주 빠지는 설정입니다 |

- Semantic Search는 사용자 본인의 자격 증명으로만 열리므로, Knox에 그 주소가 있는지만 확인합니다.
- 실행 중인 서버 옆에서 돌려도 됩니다. 점검은 자기 티켓 파일을 따로 씁니다.

<a id="check-as-user"></a>

## 사용자 계정으로 확인

`--check`는 서버 쪽 준비를 봅니다. [mcp/examples/check_as_user.py](../../mcp/examples/check_as_user.py)는 실행 중인 서버를
사용자 한 명의 계정으로 불러서, 클라이언트가 실제로 겪는 것을 봅니다. 서버를 설치한 Python으로 실행합니다.

```bash
cd /opt/cloudera-mcp-chat
venv/bin/python app/mcp/examples/check_as_user.py https://<host>:8770/mcp --env-file conf/mcp/cloudera-mcp.env
```

| 실행 | 확인하는 것 |
|---|---|
| 옵션 없음 | 아이디·비밀번호를 물어 로그인, 두 MCP 규격으로 연결, 서비스별 도구, 쓰기 문장 거절, 브리지(아이디·비밀번호 방식). 이어서 같은 비밀번호로 Kerberos 티켓을 받아 브리지(Kerberos 방식) |
| `--knox-token` | Knox 토큰을 물어 같은 내용을 확인. Kerberos 단계는 없음 |
| `--ticket-cache <파일>` | 이미 받은 Kerberos 티켓으로 브리지(Kerberos 방식)만 확인. 비밀번호를 묻지 않음 |
| `--no-kerberos` | 비밀번호로 티켓을 받는 단계를 건너뜀 |
| `--only <서비스>` | 그 서비스의 도구만 확인. 쉼표로 구분: `impala`, `ranger`, `atlas`, `semantic_search` |
| `--knox-token-url <주소>` | Kerberos 티켓으로 Knox 토큰을 받는 주소. `--env-file`에서 읽지 않을 때 |
| `--ca-bundle <파일>` | 믿을 인증서 묶음(PEM). `--env-file`에서 읽지 않을 때 |

- 읽기만 합니다. 개수와 이름만 찍고, 행·비밀번호·토큰은 찍지 않습니다.
- 서버가 로그인을 거절하면 다시 시도하지 않고 끝냅니다. 비밀번호는 서버가 받아 준 뒤에만 KDC로 보냅니다.
- `--env-file`은 Knox 토큰 주소(`KNOX_TOKEN_URL`)와 인증서 묶음(`CA_BUNDLE`)을 읽는 데만 씁니다.
- 스크립트의 출력과 `--help`는 한국어입니다. `거절`은 그 서비스가 그 계정에 허용하지 않은 것입니다(예: Ranger의 관리자용 API). `실패`가 있으면 종료 코드가 1입니다.

<a id="service"></a>

## 상시 실행과 원격 접속

서비스 파일 [mcp/deploy/cloudera-mcp.service](../../mcp/deploy/cloudera-mcp.service)는 서버를 systemd에서 `mcpclient` 계정으로 실행합니다. 이 계정이 `conf`, `secrets`, `log`, `run`의 주인이어야 합니다.
root로 실행합니다(계정이 이미 있으면 `useradd`는 뺍니다).

```bash
useradd --system --home-dir /opt/cloudera-mcp-chat --shell /sbin/nologin mcpclient
cd /opt/cloudera-mcp-chat && chown -R mcpclient:mcpclient conf secrets log run
cp app/mcp/deploy/cloudera-mcp.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now cloudera-mcp
journalctl -u cloudera-mcp -f
```

마지막 줄은 서버의 로그를 보여 줍니다.

원격 클라이언트를 받으려면 `MCP_HOST=0.0.0.0`과 `MCP_TLS_CERT`/`MCP_TLS_KEY`를 설정하세요.
LDAP 방식은 비밀번호가 요청마다 전달되므로 TLS 없이 외부에 열면 안 됩니다.

## 업그레이드

서비스를 멈추고, `app`을 새 코드로 바꾸고, "설치"의 `venv` 두 줄로 `venv`를 다시 만들고, `--check`를 돌린 뒤 서비스를 시작합니다. `conf`와 `secrets`는 그대로 둡니다. 오프라인 묶음이면 그 대신 `app`을 바꾸고 `app/mcp/deploy/install-bundle.sh`를 다시 실행합니다. 버전마다 올릴 때 할 일은 [CHANGELOG](../../CHANGELOG.ko.md)에 있습니다.

**1.1에서 올라올 때**: `SMALL_COUNT_*`, `OWN_CUSTOMER_USERS`, `RESULT_*` 설정 8개는 더 읽지 않습니다. 하나라도 남아 있으면
서버가 시작하지 않고 어느 설정인지 알려 줍니다. 값을 정책 파일로 옮긴 뒤 설정에서 지우세요. 이름이 바뀐 설정과 도구는
[CHANGELOG](../../CHANGELOG.ko.md)에 있습니다.
