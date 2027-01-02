"""Every sentence the wizard says, in English and in Korean.

A sentence is asked for by its key; the words in braces are filled in by the wizard. Both languages have every key and
the same words in braces (a test holds them to it). What a service refused with is shown as the service said it.
"""
from __future__ import annotations

import unicodedata

LANGUAGES = {"en": "English", "ko": "한국어"}
WRAP = 100      # columns: a line of the wizard's own stays within them, and within the terminal where that is narrower
NARROWEST = 60  # columns: a terminal narrower than this is written to as if it were this wide
DOCS = "https://github.com/Suya1618/cloudera-mcp-chat/blob/main/docs/{language}/{page}"

TEXTS: dict[str, dict[str, str]] = {
    "intro": {
        "en": "cloudera-mcp setup\n"
              "  Asks for the settings in 8 steps, checks each answer against the cluster, then writes: {path}\n"
              "  The cluster is not changed. What it still lacks is written up as a request for its administrator.",
        "ko": "cloudera-mcp 설정\n"
              "  설정을 8단계로 묻고, 답마다 클러스터에 확인한 뒤 이 파일에 씁니다: {path}\n"
              "  클러스터는 바꾸지 않습니다. 클러스터에 빠진 것은 클러스터 담당자에게 줄 요청서로 적습니다.",
    },
    "intro.ready": {
        "en": "\n"
              "  Have ready\n"
              "    - the server account's keytab file (no Kerberos: a service account's user name and password)\n"
              "    - the host names of those in use: Knox, LDAP directory, Impala coordinators, Ranger Admin, Atlas\n"
              "    - the user name of one person who will use the server (for the impersonation check; no password)\n"
              "  Answering\n"
              "    - Enter takes the value in [brackets]. Enter - to leave a value empty.\n"
              "    - Nothing is saved until step 8 writes the file. Ctrl-C stops without writing.\n"
              "    - To change an earlier answer, go on, write the file in step 8, and run setup again:\n"
              "      the settings written are then the defaults.",
        "ko": "\n"
              "  준비할 것\n"
              "    - 서버 계정의 keytab 파일 (Kerberos가 없으면 서비스 계정의 아이디와 비밀번호)\n"
              "    - Knox, LDAP 디렉터리, Impala 코디네이터, Ranger Admin, Atlas의 호스트 이름 (쓰는 것만)\n"
              "    - 이 서버를 쓸 사용자의 아이디 하나 (사용자 대리 확인용, 비밀번호는 필요 없음)\n"
              "  답하는 방법\n"
              "    - Enter는 [괄호] 안의 값을 씁니다. 값을 비우려면 - 를 넣습니다.\n"
              "    - 8단계에서 파일을 쓰기 전에는 아무것도 저장하지 않습니다. Ctrl-C는 쓰지 않고 끝냅니다.\n"
              "    - 지나간 답을 고치려면 8단계까지 가서 파일을 쓴 뒤 setup을 다시 실행합니다.\n"
              "      그때는 쓴 설정이 기본값으로 나옵니다.",
    },
    "stopped": {"en": "Stopped. Nothing was written.", "ko": "멈췄습니다. 쓴 것은 없습니다."},
    "stopped_written": {"en": "Stopped. The settings file was already written: {path}", "ko": "멈췄습니다. 설정 파일은 이미 썼습니다: {path}"},
    "terminal.yes_or_no": {"en": "  Answer y or n.", "ko": "  y 또는 n으로 답해 주세요."},
    "terminal.number": {"en": "Number", "ko": "번호"},
    "terminal.numbers": {"en": "Numbers (separated by commas)", "ko": "번호 (여럿이면 쉼표로)"},
    "terminal.one_number": {"en": "  Answer with a number from 1 to {most}.", "ko": "  1부터 {most}까지의 번호로 답해 주세요."},
    "terminal.some_numbers": {"en": "  Answer with numbers from 1 to {most}, such as 1,2.", "ko": "  1부터 {most}까지의 번호로 답해 주세요. 예: 1,2"},
    "needed": {"en": "  An answer is required.", "ko": "  이 항목은 답이 필요합니다."},
    "file.missing": {"en": "  No such file, or it cannot be read: {path}", "ko": "  파일이 없거나 읽을 수 없습니다: {path}"},
    "file.named_unreadable": {"en": "  The file the settings name is gone, or this account cannot read it: {path}",
                             "ko": "  설정에 적힌 파일이 없거나 이 계정이 읽을 수 없습니다: {path}"},
    "number.invalid": {"en": "  A port is a number from 1 to 65535.", "ko": "  포트는 1부터 65535까지의 숫자입니다."},
    "address.invalid": {"en": "  Enter a host name, or host:port.", "ko": "  호스트 이름 또는 호스트:포트로 적어 주세요."},
    "asking": {"en": "  Checking with the cluster... (slow if an address does not respond)", "ko": "  클러스터에 확인 중... (응답이 없으면 시간이 걸립니다)"},
    "path.link": {
        "en": "This path is a link: {path} -> {target}\n"
              "Name the file itself with --env-file, so that it is clear which file is written.",
        "ko": "이 경로는 링크입니다: {path} -> {target}\n"
              "어느 파일에 쓸지 분명하도록 --env-file에 실제 파일을 적어 주세요.",
    },
    "path.folder": {
        "en": "This path is a folder, not a file: {path}\n"
              "Name the settings file itself, such as {path}/cloudera-mcp.env.",
        "ko": "이 경로는 파일이 아니라 폴더입니다: {path}\n"
              "설정 파일 자체를 적어 주세요. 예: {path}/cloudera-mcp.env",
    },
    "root.as_owner": {"en": "Started as root: setup continues as {account}, the owner of the settings file. The file and everything it refers to are read, checked and written with that account's permissions, exactly as the server will see them.",
                     "ko": "root로 실행했습니다. 설정 파일의 주인인 {account} 계정으로 바꿔 진행합니다. 파일과 그 안에 적힌 것을 모두 그 계정의 권한으로 읽고, 확인하고, 씁니다. 서버가 실행될 때와 같은 조건입니다."},
    "root.own_file": {"en": "Started as root on a settings file owned by root. These checks cannot tell whether the account the server runs as can read this file and the files it refers to (the keytab, the password file, the certificates).",
                     "ko": "root로, root가 주인인 설정 파일에 실행합니다. 서버 실행 계정이 이 파일과 그 안에 적힌 파일(keytab, 비밀번호 파일, 인증서)을 읽을 수 있는지는 이 확인으로 알 수 없습니다."},
    "file.unreadable_value": {"en": "{path} has a setting that setup does not ask about, with a value the server cannot read ({detail}). Fix it and run setup again.",
                             "ko": "{path}에서 setup이 묻지 않는 줄에 서버가 읽을 수 없는 값이 있습니다 ({detail}). 고친 뒤 setup을 다시 실행하세요."},
    "intro.cannot_write": {
        "en": "  This account cannot write to {folder}.\n"
              "  Setup writes the new file next to the old one and then swaps them, so it needs write access to the folder. Give the folder to the account the server runs as (the chown step of the install guide), or choose another file with --env-file.",
        "ko": "  이 계정은 {folder}에 쓸 수 없습니다.\n"
              "  setup은 새 파일을 옆에 만든 뒤 바꿔 놓으므로 폴더에 쓸 수 있어야 합니다. 폴더를 서버 실행 계정에게 주거나 (설치 문서의 chown), --env-file로 다른 파일을 지정하세요.",
    },
    "intro.check_only": {"en": "This account cannot write to {folder}, so setup only runs the checks. The file is left as it is.",
                        "ko": "이 계정은 {folder}에 쓸 수 없어 확인만 합니다. 설정 파일은 그대로 둡니다."},
    "intro.old_names": {
        "en": "  The file has settings from an older version, and the server refuses to start with them: {names}\n"
              "  Setup leaves them as they are. The final check says what to use instead.",
        "ko": "  이 파일에는 옛 버전의 설정이 있고, 서버는 이 설정이 있으면 시작하지 않습니다: {names}\n"
              "  setup은 이 줄을 그대로 둡니다. 무엇으로 바꿔 적을지는 끝의 확인에서 알려 줍니다.",
    },

    "again.what": {"en": "This file already has settings the server can start with.", "ko": "이 파일에는 서버가 시작할 수 있는 설정이 이미 있습니다."},
    "again.check": {"en": "Check them against the cluster again (the settings file is not written)", "ko": "클러스터에 다시 확인만 합니다 (설정 파일은 쓰지 않음)"},
    "again.ask": {"en": "Go through the questions again, with these settings as the defaults", "ko": "지금 값을 기본값으로 질문을 다시 진행합니다"},

    "failed.what": {"en": "What would you like to do?", "ko": "어떻게 할까요?"},
    "failed.again": {"en": "Enter the answer again", "ko": "답을 다시 입력합니다"},
    "failed.keep": {"en": "Keep the answer and continue (it is checked again at the end)", "ko": "답을 그대로 두고 넘어갑니다 (끝에 다시 확인)"},
    "failed.skip": {"en": "Do not use this service", "ko": "이 서비스는 쓰지 않습니다"},
    "failed.password": {"en": "Enter the service account's password again", "ko": "서비스 계정의 비밀번호를 다시 입력합니다"},
    "advice.password": {"en": "  Likely cause: the service account's user name or password is wrong, or this service does not accept password sign-in. This password will not be sent again.",
                       "ko": "  가능한 원인: 서비스 계정의 아이디나 비밀번호가 맞지 않거나, 이 서비스가 비밀번호 로그인을 받지 않습니다. 이 비밀번호는 다시 보내지 않습니다."},
    "advice.account": {"en": "  Likely cause: this service does not know the service account, or does not accept sign-in with a password. Another service took the same password, so the password is not the cause.",
                      "ko": "  가능한 원인: 이 서비스가 서비스 계정을 모르거나 비밀번호 로그인을 받지 않습니다. 같은 비밀번호를 다른 서비스가 받아들였으므로 비밀번호가 원인은 아닙니다."},
    "advice.reach": {"en": "  Likely cause: the address or port is wrong, or a firewall blocks the path from this machine.",
                    "ko": "  가능한 원인: 주소나 포트가 틀렸거나, 이 서버에서 그 포트로 가는 길이 막혀 있습니다(방화벽)."},
    "advice.certificate": {"en": "  Likely cause: the CA bundle does not contain the CA that issued this service's certificate.",
                          "ko": "  가능한 원인: CA 인증서 묶음에 이 서비스의 인증서를 발급한 기관(CA)이 들어 있지 않습니다."},
    "advice.identity": {"en": "  Likely cause: the server's own account is not accepted (the keytab, the principal, or the host name in the address).",
                       "ko": "  가능한 원인: 서버 계정을 받아 주지 않습니다(keytab, principal, 또는 주소의 호스트 이름)."},
    "advice.name": {
        "en": "  Likely cause: the host name is not the one in the service's certificate or Kerberos principal.\n"
              "  Enter the host's fully qualified name (FQDN), not a short name, an alias or an IP address.",
        "ko": "  가능한 원인: 주소의 호스트 이름이 이 서비스의 인증서나 Kerberos principal에 쓰인 이름과 다릅니다.\n"
              "  호스트의 전체 이름(FQDN)을 적으세요. 줄인 이름, 별칭, IP 주소는 안 됩니다.",
    },
    "advice.absent": {"en": "  Likely cause: something responds at this address, but it is not this service (another service's port, or a different path).",
                     "ko": "  가능한 원인: 이 주소에서 응답은 오지만 이 서비스가 아닙니다(다른 서비스의 포트이거나 경로가 다름)."},
    "advice.other": {"en": "  The line above is the response that came back.", "ko": "  위 줄이 받은 응답입니다."},

    "backend.title": {"en": "How the server connects to the cluster", "ko": "서버가 클러스터에 접속하는 방법"},
    "backend.kind": {"en": "The server signs in to the cluster with:", "ko": "서버가 클러스터에 로그인하는 방법:"},
    "backend.kerberos": {"en": "Kerberos: the keytab of the server's proxy account (a Kerberos cluster)",
                        "ko": "Kerberos: 서버가 쓸 대리 계정의 keytab (Kerberos 클러스터)"},
    "backend.basic": {"en": "A service account's user name and password (no Kerberos)", "ko": "서비스 계정의 아이디와 비밀번호 (Kerberos 없음)"},
    "backend.keytab": {"en": "Path of the keytab file", "ko": "keytab 파일의 경로"},
    "backend.principal_found": {"en": "  Account in the keytab: {principal}", "ko": "  keytab의 계정: {principal}"},
    "backend.principal_pick": {"en": "The keytab has more than one account. Which one is the server's?", "ko": "keytab에 계정이 여러 개 있습니다. 서버가 쓸 계정:"},
    "backend.principal_unread": {"en": "  The keytab's accounts could not be listed (klist -kt).", "ko": "  keytab의 계정을 읽지 못했습니다 (klist -kt)."},
    "backend.principal": {"en": "The principal, as name@REALM", "ko": "principal (이름@REALM)"},
    "backend.principal_invalid": {"en": "  Enter it as name@REALM, for example mcpclient@EXAMPLE.COM.",
                                 "ko": "  이름@REALM으로 적어 주세요. 예: mcpclient@EXAMPLE.COM"},
    "backend.user": {"en": "The service account's user name", "ko": "서비스 계정의 아이디"},
    "backend.keep_password": {"en": "Keep the existing password file ({path})?", "ko": "있던 비밀번호 파일을 그대로 쓸까요 ({path})?"},
    "backend.no_password": {"en": "  The password file holds no password (it is empty, or not text): {path}",
                           "ko": "  비밀번호 파일에 비밀번호가 없습니다(비어 있거나 텍스트가 아님): {path}"},
    "backend.password": {"en": "Its password (not shown; it is saved in a separate file)", "ko": "비밀번호 (화면에 보이지 않고, 별도 파일에 저장합니다)"},
    "backend.password_later": {"en": "  The password is checked in step 4. Until one service has taken it, it goes to one address at a time, and after a refusal it is sent nowhere until you type it again.",
                              "ko": "  비밀번호는 4단계에서 확인합니다. 한 서비스가 받아들일 때까지는 주소 하나씩에만 보내고, 거절되면 다시 입력할 때까지 어디에도 보내지 않습니다."},
    "backend.not_sent": {"en": "  Not checked: the server's own sign-in was refused earlier, and it is not sent again.",
                        "ko": "  확인하지 않았습니다. 앞에서 서버 계정의 로그인이 거절되어 다시 보내지 않습니다."},

    "trust.title": {"en": "The cluster's CA certificates", "ko": "클러스터의 CA 인증서"},
    "trust.about": {
        "en": "  The CA certificates that issued the TLS certificates of Impala, Ranger, Atlas and Knox.\n"
              "  If the cluster uses publicly trusted certificates, enter - to use the system's certificates.",
        "ko": "  클러스터 서비스(Impala, Ranger, Atlas, Knox)의 TLS 인증서를 발급한 기관(CA)의 인증서입니다.\n"
              "  공인 인증서를 쓰는 클러스터면 - 를 넣어 시스템의 인증서를 씁니다.",
    },
    "trust.bundle": {"en": "CA bundle file (PEM)", "ko": "CA 인증서 묶음 파일(PEM)"},
    "trust.system": {"en": "  The system's certificates will be used.", "ko": "  시스템의 인증서를 씁니다."},
    "trust.unreadable": {"en": "  It cannot be loaded as a CA bundle (PEM): {detail}", "ko": "  CA 인증서 묶음(PEM)으로 읽을 수 없습니다: {detail}"},
    "trust.count": {"en": "  Certificates in the file: {count}", "ko": "  들어 있는 인증서: {count}개"},

    "callers.title": {"en": "How users sign in to the server", "ko": "사용자가 서버에 로그인하는 방법"},
    "callers.kinds": {"en": "Users sign in with (one or more):", "ko": "사용자의 로그인 방식 (하나 이상):"},
    "callers.knox": {"en": "A Knox token", "ko": "Knox 토큰"},
    "callers.ldap": {"en": "A user name and password, verified against the LDAP directory", "ko": "아이디와 비밀번호 (LDAP 디렉터리에서 확인)"},
    "callers.oauth": {"en": "A sign-in server (OAuth 2.1 / OpenID Connect)", "ko": "로그인 서버 (OAuth 2.1 / OpenID Connect)"},
    "knox.file_kept": {"en": "  Knox's signing keys are read from a file, as before: {path}", "ko": "  Knox의 서명 키는 전처럼 파일에서 읽습니다: {path}"},
    "knox.keep": {"en": "Keep the address of Knox's signing keys as it is ({url})?", "ko": "Knox 서명 키의 주소를 그대로 둘까요 ({url})?"},
    "knox.address": {"en": "Knox address (host, or host:port)", "ko": "Knox의 주소 (호스트 또는 호스트:포트)"},
    "knox.found": {"en": "  Knox topologies with a signing key at that address: {names}", "ko": "  그 주소에서 서명 키를 주는 Knox 토폴로지: {names}"},
    "knox.same_keys": {"en": "  They use the same signing key, so any of them works.", "ko": "  서명 키가 같아서 어느 것을 골라도 됩니다."},
    "knox.differ": {"en": "  Their signing keys differ: choose the one users get their tokens from.",
                   "ko": "  서명 키가 서로 다릅니다. 사용자가 토큰을 받는 토폴로지를 고르세요."},
    "knox.none_found": {"en": "  Knox has no signing key under the usual topology names ({names}).",
                       "ko": "  Knox에 흔한 토폴로지 이름({names})으로는 서명 키가 없습니다."},
    "knox.topology": {"en": "The Knox topology that issues the users' tokens", "ko": "사용자의 토큰을 발급하는 Knox 토폴로지"},
    "ldap.url": {"en": "LDAP directory (host, or an ldaps:// address)", "ko": "LDAP 디렉터리 (호스트 또는 ldaps:// 주소)"},
    "ldap.clear_text": {"en": "  ldap:// sends passwords over the network unencrypted. Use ldaps:// if the directory supports it.",
                       "ko": "  ldap://은 비밀번호가 암호화되지 않고 네트워크를 지납니다. 디렉터리가 지원하면 ldaps://을 쓰세요."},
    "ldap.kind": {"en": "How the directory names a user (the DN pattern):", "ko": "디렉터리에서 사용자를 가리키는 이름(DN)의 규칙:"},
    "ldap.freeipa": {"en": "FreeIPA: uid=<user>,cn=users,cn=accounts,<domain>", "ko": "FreeIPA: uid=<아이디>,cn=users,cn=accounts,<도메인>"},
    "ldap.other": {"en": "Another pattern (you enter it)", "ko": "다른 규칙을 직접 적습니다"},
    "ldap.domain": {"en": "The directory's domain, such as corp.example.com", "ko": "디렉터리의 도메인. 예: corp.example.com"},
    "ldap.domain_invalid": {"en": "  Enter the domain as names separated by dots, for example corp.example.com.",
                           "ko": "  도메인은 이름을 점으로 이어 적어 주세요. 예: corp.example.com"},
    "ldap.pattern": {"en": "The DN pattern, with {{user}} where the user name goes", "ko": "DN 규칙. 아이디가 들어갈 자리에 {{user}}"},
    "ldap.pattern_invalid": {"en": "  The pattern needs {{user}} in it, as in uid={{user}},ou=people,dc=example,dc=com.",
                            "ko": "  규칙에 {{user}}가 있어야 합니다. 예: uid={{user}},ou=people,dc=example,dc=com"},
    "ldap.try_about": {
        "en": "  The pattern can only be verified by an actual sign-in. You can try one account now.\n"
              "  Its password is sent to the directory once, and not again if it is refused.",
        "ko": "  규칙이 맞는지는 실제로 로그인해 봐야 압니다. 지금 계정 하나로 해 볼 수 있습니다.\n"
              "  비밀번호는 디렉터리에 한 번만 보내고, 거절되면 다시 보내지 않습니다.",
    },
    "ldap.try_user": {"en": "User name to try the sign-in with (Enter to skip)", "ko": "로그인해 볼 아이디 (건너뛰려면 Enter)"},
    "ldap.try_skipped": {"en": "  The sign-in was not tried.", "ko": "  로그인은 해 보지 않았습니다."},
    "ldap.try_password": {"en": "Password of {user} (not shown)", "ko": "{user}의 비밀번호 (화면에 보이지 않습니다)"},
    "ldap.try_unavailable": {"en": "  The directory could not be reached: {detail}", "ko": "  디렉터리에 닿지 못했습니다: {detail}"},
    "ldap.try_refused": {
        "en": "  Refused: {detail}\n"
              "  The pattern or the password is wrong. It was not sent again.",
        "ko": "  거절됨: {detail}\n"
              "  규칙이나 비밀번호가 맞지 않습니다. 다시 보내지 않았습니다.",
    },
    "ldap.try_what": {"en": "What would you like to do?", "ko": "어떻게 할까요?"},
    "ldap.try_again": {"en": "Change the directory's address or the pattern", "ko": "디렉터리 주소나 규칙을 고칩니다"},
    "ldap.try_keep": {"en": "Keep them and continue", "ko": "그대로 두고 넘어갑니다"},
    "ldap.try_ok": {"en": "  ok      {user} signed in to the directory", "ko": "  ok      {user} 계정으로 디렉터리에 로그인됨"},
    "oauth.issuer": {"en": "The sign-in server's issuer URL (https://...), exactly as the sign-in server writes it",
                    "ko": "로그인 서버의 발급자 주소 (https://...), 로그인 서버가 적는 글자 그대로"},
    "oauth.issuer_invalid": {"en": "  The issuer must be an https:// address.", "ko": "  발급자는 https:// 주소여야 합니다."},
    "oauth.public_url": {"en": "This server's address as clients will enter it (the sign-in server issues tokens for it)",
                        "ko": "클라이언트가 적을 이 서버의 주소 (로그인 서버가 이 주소 앞으로 토큰을 발급합니다)"},
    "oauth.domains": {"en": "Mail domains whose users are cluster users (kim@corp.example.com becomes kim). Enter - for none",
                     "ko": "클러스터 사용자로 볼 메일 도메인 (kim@corp.example.com은 kim). 없으면 - 입력"},
    "oauth.more": {"en": "  The other OAUTH_ settings (audience, user map, scopes): {doc}", "ko": "  그 밖의 OAUTH_ 설정(대상, 사용자 대응표, 범위): {doc}"},

    "services.title": {"en": "Services", "ko": "서비스"},
    "services.impala.use": {"en": "Use Impala?", "ko": "Impala를 쓰나요?"},
    "services.impala.hosts": {"en": "Impala coordinator hosts (separated by commas)", "ko": "Impala 코디네이터 호스트 (여럿이면 쉼표로)"},
    "services.impala.hosts_only": {"en": "  Host names only: the port is the next question.", "ko": "  호스트 이름만 적어 주세요. 포트는 다음 질문입니다."},
    "services.impala.port": {"en": "Impala's HiveServer2 HTTP port", "ko": "Impala의 HiveServer2 HTTP 포트"},
    "services.ranger.use": {"en": "Use Ranger?", "ko": "Ranger를 쓰나요?"},
    "services.ranger.url": {"en": "Ranger Admin (host, host:port or a full address)", "ko": "Ranger Admin (호스트, 호스트:포트 또는 전체 주소)"},
    "services.atlas.use": {"en": "Use Atlas?", "ko": "Atlas를 쓰나요?"},
    "services.atlas.url": {"en": "Atlas (host, host:port or a full address)", "ko": "Atlas (호스트, 호스트:포트 또는 전체 주소)"},
    "services.clear_text": {
        "en": "  Not an https address: {url}\n"
              "  The service account's password would cross the network unencrypted, now and on every request the server makes.",
        "ko": "  https 주소가 아닙니다: {url}\n"
              "  서비스 계정의 비밀번호가 지금도, 서버의 요청마다도 암호화되지 않고 네트워크를 지납니다.",
    },
    "services.clear_text_use": {"en": "Use this address anyway?", "ko": "그래도 이 주소를 쓸까요?"},
    "services.search.https": {"en": "  This address must be https: the user's own credentials are sent to it, and the server will not start otherwise.",
                             "ko": "  https 주소여야 합니다. 사용자의 로그인 정보가 이 주소로 가며, 다른 주소로는 서버가 시작하지 않습니다."},
    "services.search.use": {"en": "Use Semantic Search (OpenSearch, through Knox)?", "ko": "Semantic Search(OpenSearch, Knox 경유)를 쓰나요?"},
    "services.search.note": {"en": "  What the cluster needs for this: {doc}", "ko": "  클러스터에 필요한 준비: {doc}"},
    "services.search.ldap": {"en": "Its address for users who sign in with a password", "ko": "아이디·비밀번호로 로그인한 사용자용 주소"},
    "services.search.knox": {"en": "Its address for users who sign in with a Knox token", "ko": "Knox 토큰으로 로그인한 사용자용 주소"},
    "services.none": {"en": "  The server needs at least one service. The questions are asked again.", "ko": "  서비스가 하나는 있어야 합니다. 다시 묻습니다."},

    "delegation.title": {"en": "Acting for users (impersonation)", "ko": "사용자 대리 (impersonation)"},
    "delegation.about": {
        "en": "  The server ({account}) calls each service on behalf of the user who made the request.\n"
              "  The cluster must allow that.\n"
              "  It is checked now with one user name: no data is read, and no password is needed.",
        "ko": "  서버({account})는 요청한 사용자를 대신해 각 서비스를 호출합니다.\n"
              "  클러스터가 이것을 허용해야 합니다.\n"
              "  아이디 하나로 지금 확인합니다. 자료는 읽지 않고 비밀번호도 필요 없습니다.",
    },
    "delegation.nothing": {"en": "  No Impala, Ranger or Atlas has answered the server's own account yet, so impersonation cannot be checked.",
                          "ko": "  서버 자신의 계정으로 응답한 Impala, Ranger, Atlas가 없어 사용자 대리는 확인할 수 없습니다."},
    "delegation.off": {"en": "  IMPERSONATE is false in the settings file: this server does not act for users, so there is nothing to check.",
                      "ko": "  설정 파일에 IMPERSONATE=false가 있습니다. 이 서버는 사용자를 대리하지 않으므로 확인할 것이 없습니다."},
    "delegation.user": {"en": "User name of someone who will use the server (Enter to skip)", "ko": "서버를 쓸 사용자의 아이디 (건너뛰려면 Enter)"},
    "delegation.user_offered": {"en": "User name of someone who will use the server (enter - to skip)", "ko": "서버를 쓸 사용자의 아이디 (건너뛰려면 - 입력)"},
    "delegation.invalid": {"en": "  That is not a user name.", "ko": "  아이디로 쓸 수 없는 글자가 있습니다."},
    "delegation.skipped": {"en": "  Not checked. This is the setting a new cluster most often lacks, so check it before users start.",
                          "ko": "  확인하지 않았습니다. 새 클러스터에서 가장 자주 빠지는 설정이니 사용 전에 확인하세요."},
    "delegation.ok": {"en": "  The cluster allows the server to act for {user}.", "ko": "  클러스터가 서버의 {user} 대리를 허용합니다."},
    "delegation.refused": {
        "en": "  Not allowed yet by: {services}.\n"
              "  The request for the cluster's administrator is listed at the end.",
        "ko": "  아직 허용하지 않는 서비스: {services}.\n"
              "  클러스터 담당자에게 요청할 내용은 끝에 정리합니다.",
    },
    "delegation.unanswered": {"en": "  Did not answer when asked for {user}: {services}. That is not a refusal; it is asked again at the end.",
                             "ko": "  {user} 대리로 물었을 때 답하지 않은 서비스: {services}. 거절은 아닙니다. 끝에 다시 확인합니다."},

    "serving.title": {"en": "How clients connect to the server", "ko": "클라이언트가 서버에 접속하는 방법"},
    "serving.port": {"en": "The port the server listens on", "ko": "서버가 접속을 받는 포트"},
    "serving.remote": {"en": "Will clients on other machines connect?", "ko": "다른 장비의 클라이언트가 접속하나요?"},
    "serving.local": {"en": "  The server listens on this machine only ({host}).", "ko": "  서버는 이 장비 안에서 오는 접속만 받습니다 ({host})."},
    "serving.cert": {"en": "The server's TLS certificate file (PEM). Enter - for none", "ko": "서버의 TLS 인증서 파일(PEM). 없으면 - 입력"},
    "serving.key": {"en": "The certificate's private key file (PEM)", "ko": "인증서의 개인 키 파일(PEM)"},
    "serving.key_needed": {"en": "  A certificate is used with its key. The certificate is asked for again: enter - there to serve without TLS.",
                          "ko": "  인증서는 키와 함께 씁니다. 인증서를 다시 묻습니다. TLS 없이 받으려면 거기서 -를 입력하세요."},
    "serving.pair": {"en": "  The certificate and the key cannot be used together: {detail}", "ko": "  인증서와 키를 함께 쓸 수 없습니다: {detail}"},
    "serving.no_tls": {"en": "  No TLS: put a TLS proxy in front before the server is reachable from outside this network.",
                      "ko": "  TLS 없이 받습니다. 이 네트워크 밖에 열기 전에 앞에 TLS 프록시를 두세요."},
    "serving.no_tls_ldap": {"en": "  Without TLS, the passwords users sign in with cross the network unencrypted. Put a TLS proxy in front, or give the server a certificate.",
                           "ko": "  TLS가 없으면 사용자의 비밀번호가 암호화되지 않고 네트워크를 지납니다. 앞에 TLS 프록시를 두거나 서버에 인증서를 주세요."},

    "files.title": {"en": "Where the server keeps its files", "ko": "서버가 파일을 두는 곳"},
    "files.no_home": {"en": "  The settings file is not in the standard layout (conf/mcp/), so these stay as they are: AUDIT_LOG, KRB_CCACHE.",
                     "ko": "  설정 파일이 표준 배치(conf/mcp/)에 있지 않아 AUDIT_LOG, KRB_CCACHE는 그대로 둡니다."},
    "files.no_home_log": {"en": "  The settings file is not in the standard layout (conf/mcp/), so AUDIT_LOG stays as it is.",
                         "ko": "  설정 파일이 표준 배치(conf/mcp/)에 있지 않아 AUDIT_LOG는 그대로 둡니다."},
    "files.standard": {"en": "Keep the audit log in log/ and the server's Kerberos ticket in run/, under {home}?",
                      "ko": "감사 로그는 log/에, 서버의 Kerberos 티켓은 run/에 둘까요 ({home} 아래)?"},
    "files.standard_log": {"en": "Keep the audit log in log/, under {home}?", "ko": "감사 로그를 log/에 둘까요 ({home} 아래)?"},
    "files.standard_ticket": {"en": "Keep the server's Kerberos ticket in run/, under {home}?",
                             "ko": "서버의 Kerberos 티켓을 run/에 둘까요 ({home} 아래)?"},

    "write.title": {"en": "Writing the settings", "ko": "설정 쓰기"},
    "write.list": {"en": "  Settings to write:", "ko": "  쓸 설정:"},
    "write.list_again": {"en": "  Settings to write (unmarked lines are unchanged):", "ko": "  쓸 설정 (표시가 없는 줄은 전과 같음):"},
    "write.changed": {"en": "changed", "ko": "바뀜"},
    "write.new": {"en": "new", "ko": "새로 씀"},
    "write.off": {"en": "switched off", "ko": "끔"},
    "write.others": {"en": "  Other settings in the file stay as they are.", "ko": "  파일의 다른 설정은 그대로 둡니다."},
    "write.password_file": {"en": "  The password is saved to: {path}", "ko": "  비밀번호를 쓸 파일: {path}"},
    "write.would_not_start": {"en": "  The server would not start with this file as it is (see the lines above). You can still write it and fix it afterwards.",
                             "ko": "  이대로는 서버가 이 파일로 시작하지 않습니다(위 줄). 그래도 쓴 뒤에 고칠 수 있습니다."},
    "write.confirm": {"en": "Write {path}?", "ko": "{path}에 쓸까요?"},
    "write.backup": {"en": "  Backup of the previous file: {path}", "ko": "  전의 파일은 여기 남깁니다: {path}"},
    "write.done": {"en": "  Written: {path}", "ko": "  썼습니다: {path}"},
    "write.no_room": {
        "en": "  This account cannot write here: {folder}\n"
              "  This file goes there: {path}\n"
              "  Put it right from another terminal (the folder's owner or mode, or what is in its place), then check again.",
        "ko": "  이 계정은 여기에 쓸 수 없습니다: {folder}\n"
              "  이 파일을 둘 곳입니다: {path}\n"
              "  다른 터미널에서 고친 뒤(폴더의 주인이나 권한, 또는 그 자리에 있는 것) 다시 확인하세요.",
    },
    "write.no_room_again": {"en": "Check it again?", "ko": "다시 확인할까요?"},
    "write.no_room_stop": {"en": "this account cannot write here: {folder}. Nothing was written.",
                          "ko": "이 계정은 여기에 쓸 수 없습니다: {folder}. 아무것도 쓰지 않았습니다."},

    "check.title": {"en": "Checking the settings against the cluster", "ko": "설정 전체를 클러스터에 확인"},
    "label.knox_keys": {"en": "Knox signing keys", "ko": "Knox 서명 키"},
    "label.oauth_keys": {"en": "Sign-in server keys", "ko": "로그인 서버 서명 키"},
    "said.ticket": {"en": "ticket issued for {account}", "ko": "{account}의 티켓을 받았습니다"},
    "said.keys": {"en": "signing keys received: {count}", "ko": "서명 키 {count}개를 받았습니다"},
    "said.issuer_keys": {"en": "{issuer}: signing keys received: {count}", "ko": "{issuer}: 서명 키 {count}개를 받았습니다"},
    "said.answers": {"en": "{url} responds", "ko": "{url} 응답"},
    "said.own": {"en": "responds (runs as {who})", "ko": "응답 ({who} 계정으로 실행)"},
    "said.for_user": {"en": "responds on behalf of {who}", "ko": "{who} 대리로 응답"},
    "said.guarded": {"en": "responds through {topology} (asks for sign-in, as expected)", "ko": "{topology}에서 응답 (로그인을 요구함, 정상)"},
    "check.would_not_start": {"en": "  The server would not start with these settings. Fix the lines above and run setup again.",
                             "ko": "  이 설정으로는 서버가 시작하지 않습니다. 위 줄을 고친 뒤 setup을 다시 실행하세요."},
    "check.ticket_first": {"en": "  The services were not checked: without the server's Kerberos ticket all of them would refuse.",
                          "ko": "  서비스는 확인하지 않았습니다. 서버의 Kerberos 티켓이 없으면 모두 거절합니다."},
    "check.for_user": {"en": "for {user}", "ko": "{user} 대리"},
    "check.no_user": {"en": "  Impersonation was not checked. Run setup again and enter a user name to check it.",
                     "ko": "  사용자 대리는 확인하지 않았습니다. setup을 다시 실행해 아이디를 넣으면 확인합니다."},
    "check.no_search": {"en": "  Signing in to Semantic Search was not checked: it takes a user's own credentials. Once the server runs, call semantic_search_list_indices as a user.",
                       "ko": "  Semantic Search 로그인은 확인하지 않았습니다. 사용자 본인의 로그인 정보가 필요합니다. 서버를 띄운 뒤 사용자 계정으로 semantic_search_list_indices를 불러 보세요."},
    "check.passed": {"en": "All checks passed.", "ko": "모든 확인을 통과했습니다."},
    "check.passed_untried": {"en": "The checks that were run passed.", "ko": "실행한 확인은 통과했습니다."},
    "untried.impersonation": {"en": "whether Impala, Ranger and Atlas let the server act for users (no user name was given)",
                             "ko": "Impala, Ranger, Atlas가 서버의 사용자 대리를 허용하는지 (아이디를 넣지 않음)"},
    "untried.search": {"en": "signing in to Semantic Search (it takes a user's own credentials)", "ko": "Semantic Search 로그인 (사용자 본인의 로그인 정보가 필요함)"},
    "check.sheet": {"en": "The request above is also saved in: {path}", "ko": "위 요청서는 이 파일에도 있습니다: {path}"},
    "check.sheet_cleared": {"en": "The request from an earlier run was replaced with this result: {path}", "ko": "전에 만든 요청서를 지금 결과로 바꿨습니다: {path}"},
    "check.sheet_unsaved": {"en": "The request above could not be saved to {path}: {detail}", "ko": "위 요청서를 {path}에 저장하지 못했습니다: {detail}"},
    "check.sheet_stale": {"en": "The earlier request in {path} could not be replaced ({detail}). It is out of date.",
                         "ko": "전에 만든 요청서({path})를 바꾸지 못했습니다 ({detail}). 그 내용은 지금 결과와 다릅니다."},

    "sheet.title": {"en": "cloudera-mcp: what the cluster still needs ({when}, checked from {host})",
                   "ko": "cloudera-mcp: 클러스터에 필요한 작업 ({when}, 확인한 서버 {host})"},
    "sheet.none": {"en": "cloudera-mcp: nothing is left to do on the cluster's side ({when}, checked from {host})",
                  "ko": "cloudera-mcp: 클러스터에 남은 작업이 없습니다 ({when}, 확인한 서버 {host})"},
    "sheet.none_untried": {
        "en": "cloudera-mcp: nothing to do on the cluster's side was found ({when}, checked from {host})\n"
              "Not checked: {what}",
        "ko": "cloudera-mcp: 실행한 확인에서는 클러스터에 남은 작업이 없습니다 ({when}, 확인한 서버 {host})\n"
              "확인하지 않은 것: {what}",
    },
    "sheet.account": {"en": "The server's account: {account}", "ko": "서버 계정: {account}"},
    "sheet.asked": {"en": "Checked", "ko": "확인한 것"},
    "sheet.answer": {"en": "Response", "ko": "받은 응답"},
    "sheet.todo": {"en": "To do", "ko": "할 일"},
    "sheet.after": {"en": "Afterwards, check again on the server: {command}", "ko": "작업 뒤 서버에서 다시 확인: {command}"},
    "request.identity.title": {"en": "The server's account could not sign in", "ko": "서버 계정으로 로그인하지 못했습니다"},
    "request.identity.todo": {"en": "Check that the keytab belongs to {account}, that the account exists in the realm, and that this machine's /etc/krb5.conf has the realm and its KDC. An address must use the host name that is in the service's Kerberos principal.",
                             "ko": "keytab이 {account}의 것인지, 그 계정이 realm에 있는지, 이 서버의 /etc/krb5.conf에 realm과 KDC가 적혀 있는지 확인합니다. 주소에는 서비스의 Kerberos principal에 쓰인 호스트 이름을 써야 합니다."},
    "request.password.title": {"en": "A service did not accept the service account's sign-in", "ko": "서비스가 서비스 계정의 로그인을 받지 않았습니다"},
    "request.password.todo": {"en": "Check that the account {account} exists where this service looks up users, that the password given to the server is that account's, and that the account is not locked. After the refusal the server did not send the password again.",
                             "ko": "{account} 계정이 이 서비스가 사용자를 찾는 곳에 있는지, 서버에 준 비밀번호가 그 계정의 것인지, 계정이 잠기지 않았는지 확인합니다. 거절된 뒤에는 서버가 비밀번호를 다시 보내지 않았습니다."},
    "request.account.title": {"en": "A service did not accept the service account's sign-in", "ko": "서비스가 서비스 계정의 로그인을 받지 않았습니다"},
    "request.account.todo": {"en": "Check that the account {account} exists where this service looks up users, that it is not locked there, and that the service accepts sign-in with a user name and a password. Another service accepted the same password.",
                            "ko": "{account} 계정이 이 서비스가 사용자를 찾는 곳에 있는지, 거기서 잠기지 않았는지, 이 서비스가 아이디와 비밀번호 로그인을 받는지 확인합니다. 같은 비밀번호를 다른 서비스는 받아들였습니다."},
    "request.reach.title": {"en": "The server could not reach it", "ko": "서버에서 닿지 않습니다"},
    "request.reach.todo": {"en": "Check that the address and port are the service's, and open the network path from this machine to it.",
                          "ko": "주소와 포트가 그 서비스의 것인지 확인하고, 이 서버에서 그 포트로 가는 네트워크 경로를 엽니다."},
    "request.certificate.title": {"en": "Its certificate is not trusted", "ko": "인증서를 믿을 수 없습니다"},
    "request.certificate.todo": {"en": "Send the certificate of the CA that issued this service's certificate, as PEM. It goes into the server's CA bundle (CA_BUNDLE).",
                                "ko": "이 서비스의 인증서를 발급한 기관(CA)의 인증서를 PEM으로 보내 주세요. 서버의 CA 인증서 묶음(CA_BUNDLE)에 넣습니다."},
    "request.name.title": {"en": "The host name in the address does not match the service", "ko": "주소의 호스트 이름이 서비스의 이름과 다릅니다"},
    "request.name.todo": {"en": "Provide the fully qualified host name (FQDN) this service has in its certificate and in its Kerberos principal (<service>/<host>@<REALM>). The address in the server's settings will be changed to that name.",
                         "ko": "이 서비스의 인증서와 Kerberos principal(<서비스>/<호스트>@<REALM>)에 쓰인 호스트의 전체 이름(FQDN)을 알려 주세요. 서버 설정의 주소를 그 이름으로 고칩니다."},
    "request.absent.title": {"en": "This service is not at that address", "ko": "그 주소에 이 서비스가 없습니다"},
    "request.absent.todo": {"en": "Provide the address and port of this service. Something else responded at the address above (HTTP 404).",
                           "ko": "이 서비스의 주소와 포트를 알려 주세요. 위 주소에서는 다른 것이 응답했습니다(HTTP 404)."},
    "request.other.title": {"en": "It did not respond as expected", "ko": "예상과 다른 응답을 받았습니다"},
    "request.other.todo": {"en": "Look at the response above together with the service's own log.", "ko": "위의 응답을 그 서비스의 로그와 함께 확인합니다."},
    "request.delegation.impala.title": {"en": "Impala does not allow the server to impersonate users",
                                       "ko": "Impala가 서버의 사용자 대리(impersonation)를 허용하지 않습니다"},
    "request.delegation.impala.todo": {
        "en": "Cloudera Manager > Impala > Configuration > Proxy User Configuration\n"
              "(authorized_proxy_user_config):\n"
              "    {account}=<the users of this server, separated by commas; * for all>\n"
              "The user this was checked with ({user}) must be among them. Then restart Impala.\n"
              "Do not use the group form (authorized_proxy_group_config): Impala refuses to start with it where the Hadoop group mapping is ShellBasedUnixGroupsMapping.",
        "ko": "Cloudera Manager > Impala > 구성 > Proxy User Configuration (authorized_proxy_user_config):\n"
              "    {account}=<이 서버를 쓸 사용자들, 쉼표로 구분. 모두면 *>\n"
              "확인에 쓴 사용자({user})도 그 안에 있어야 합니다. 넣은 뒤 Impala를 재시작합니다.\n"
              "그룹 방식(authorized_proxy_group_config)은 쓰지 않습니다. Hadoop 그룹 매핑이 ShellBasedUnixGroupsMapping이면 Impala가 시작을 거부합니다.",
    },
    "request.delegation.ranger.title": {"en": "Ranger does not allow the server to impersonate users",
                                       "ko": "Ranger가 서버의 사용자 대리(impersonation)를 허용하지 않습니다"},
    "request.delegation.ranger.todo": {
        "en": "Cloudera Manager > Ranger > Configuration > safety valve for ranger-admin-site.xml:\n"
              "    ranger.proxyuser.{account}.hosts=*\n"
              "    ranger.proxyuser.{account}.groups=<a group the users of this server are in>\n"
              "The user this was checked with ({user}) must be in that group. Then restart Ranger Admin.",
        "ko": "Cloudera Manager > Ranger > 구성 > Ranger Admin의 ranger-admin-site.xml 안전 밸브:\n"
              "    ranger.proxyuser.{account}.hosts=*\n"
              "    ranger.proxyuser.{account}.groups=<이 서버를 쓸 사용자들이 속한 그룹>\n"
              "확인에 쓴 사용자({user})도 그 그룹에 있어야 합니다. 넣은 뒤 Ranger Admin을 재시작합니다.",
    },
    "request.delegation.atlas.title": {"en": "Atlas does not allow the server to impersonate users",
                                      "ko": "Atlas가 서버의 사용자 대리(impersonation)를 허용하지 않습니다"},
    "request.delegation.atlas.todo": {
        "en": "Cloudera Manager > Atlas > Configuration > safety valve for atlas-application.properties:\n"
              "    atlas.proxyuser.{account}.hosts=*\n"
              "    atlas.proxyuser.{account}.groups=<a group the users of this server are in>\n"
              "The user this was checked with ({user}) must be in that group. Then restart Atlas.",
        "ko": "Cloudera Manager > Atlas > 구성 > Atlas Server의 atlas-application.properties 안전 밸브:\n"
              "    atlas.proxyuser.{account}.hosts=*\n"
              "    atlas.proxyuser.{account}.groups=<이 서버를 쓸 사용자들이 속한 그룹>\n"
              "확인에 쓴 사용자({user})도 그 그룹에 있어야 합니다. 넣은 뒤 Atlas를 재시작합니다.",
    },

    "next.title": {"en": "Next steps", "ko": "다음 할 일"},
    "next.start": {"en": "  Start the server:      {command} --env-file {path}", "ko": "  서버 실행:             {command} --env-file {path}"},
    "next.check": {"en": "  Check again any time:  {command} --env-file {path} --check",
                  "ko": "  언제든 다시 점검:      {command} --env-file {path} --check"},
    "next.docs": {"en": "  Registering it as a service, checking as a user, connecting clients: {doc}",
                 "ko": "  서비스 등록, 사용자 계정으로 확인, 클라이언트 연결: {doc}"},
}


def wide(text: str) -> int:
    """The columns a terminal gives a text: two for a Korean letter."""
    return sum(2 if unicodedata.east_asian_width(letter) in "WF" else 1 for letter in text)


def _filled(words: list[str], lead: str, under: str, limit: int) -> list[str]:
    lines, current = [], ""
    for word in words:
        longer = f"{current} {word}" if current else (under if lines else lead) + word
        if current and wide(longer) > limit:
            lines.append(current)
            current = under + word
        else:
            current = longer
    return [*lines, current]


def fold(text: str, width: int = WRAP) -> str:
    """The text with no line wider than `width`: a line that is longer goes on below, under its own start (and under
    the words of a list's item, not under its dash), in lines of about the same length, so that the last one is not
    a single word. A word is never broken."""
    lines = []
    for line in text.split("\n"):
        if wide(line) <= width:
            lines.append(line)
            continue
        lead = " " * (len(line) - len(line.lstrip(" ")))
        under = lead + ("  " if line.lstrip().startswith("- ") else "")
        words = line.strip().split(" ")
        fewest = _filled(words, lead, under, width)
        for narrower in range(wide(line) // len(fewest), width):      # the narrowest that takes no more lines
            evener = _filled(words, lead, under, narrower)
            if len(evener) == len(fewest):
                fewest = evener
                break
        lines += fewest
    return "\n".join(lines)


class Words:
    """The wizard's sentences in one language."""

    def __init__(self, language: str, width: int = WRAP):
        self.language = language if language in LANGUAGES else "en"
        self.width = max(NARROWEST, min(WRAP, width))      # of the lines shown

    def __call__(self, key: str, **fill) -> str:
        return TEXTS[key][self.language].format(**fill)

    def lines(self, key: str, indent: int = 0, **fill) -> str:
        """The sentence for showing, `indent` columns in: folded to the width before its words in braces are filled
        in, so that a path or an address stays on the line of the words that say what it is. A sentence that quotes
        what a service or the system said (`detail`) is folded with those words in it: they are a sentence too."""
        width = self.width - indent
        if "detail" in fill:
            return fold(TEXTS[key][self.language].format(**fill), width)
        return fold(TEXTS[key][self.language], width).format(**fill)

    def doc(self, page: str) -> str:
        return DOCS.format(language=self.language, page=page)
