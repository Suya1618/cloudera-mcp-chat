"""`cloudera-mcp setup`: what it asks, what it tries against the cluster, what it writes, and what it leaves alone."""
import datetime
import logging
import os
import re
import shutil
import stat
import string
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from cloudera_mcp import server as server_module
from cloudera_mcp.diagnose import FAILED, OK, Finding
from cloudera_mcp.errors import AuthError
from cloudera_mcp.settings import Settings, load_env_file
from cloudera_mcp.wizard import cluster as cluster_module
from cloudera_mcp.wizard import envfile, flow
from cloudera_mcp.wizard.texts import LANGUAGES, TEXTS
from test_diagnose import Coordinators, Rest

EXAMPLE = Path(__file__).resolve().parents[1] / "deploy" / "cloudera-mcp.env.example"
SOURCE = Path(__file__).resolve().parents[1] / "src" / "cloudera_mcp" / "wizard"

# The answers of a site with Kerberos, Knox tokens and a FreeIPA directory, one list for each step.
BACKEND = ["", ""]                                                  # Kerberos; the only keytab in secrets/
TRUST = [""]                                                        # the bundle in conf/
CALLERS = ["", "knox1.corp.test", "", "ipa1.corp.test", "", "", ""]   # Knox and LDAP; the topology found; FreeIPA; the realm's domain; no sign-in
SERVICES = ["", "impala1.corp.test,impala2.corp.test", "", "", "ranger1.corp.test", "", "atlas1.corp.test", ""]   # no Semantic Search
SERVING = ["", ""]                                                  # port 8770, this machine only
FILES = [""]                                                        # log/ and run/
WRITE = [""]


def a_site(user="kim"):
    return [*BACKEND, *TRUST, *CALLERS, *SERVICES, user, *SERVING, *FILES, *WRITE]


class Made:
    """A cluster as the wizard sees it. `refuses`: services that do not let the server act for a user. `down`:
    services that do not answer at all."""

    def __init__(self, refuses=(), down=(), principals=("mcpclient@CORP.TEST",), sign_in=None, password=None, no_ticket=False):
        self.refuses, self.down, self.accounts, self.sign_in_answer = set(refuses), set(down), list(principals), sign_in
        self.asked, self.signed_in, self.closed = [], [], False
        self.password, self.sent = password, []          # the service account's password, and each one a service was sent
        self.no_ticket, self.tickets = no_ticket, 0      # a keytab the realm does not take, and how often it was tried
        self.environment = {}
        self.says = {}          # what a service answers the server itself, in the words a real one used
        self.topologies = {"homepage": frozenset({"3f8a"})}          # of Knox, each with the ids of its signing keys

    def close(self):
        self.closed = True

    def principals(self, keytab):
        return self.accounts

    def ticket(self, settings):
        self.environment = dict(os.environ)          # what a kinit started now would be given
        if settings.backend_auth != "kerberos":
            return []
        self.tickets += 1
        if self.no_ticket:
            return [Finding(FAILED, "Kerberos", f"kinit failed for {settings.krb_principal} with {settings.krb_keytab}: Client not found in Kerberos database")]
        return [Finding(OK, "Kerberos", f"ticket for {settings.krb_principal}")]

    def knox_topologies(self, address, ca_bundle):
        return None if self.topologies is None else dict(self.topologies)

    def callers(self, settings):
        found = []
        if "knox" in settings.caller_auth:
            found.append(Finding(OK, "Knox signing keys", f"key ids: 3f8a ({settings.knox_jwks_url})"))
        if "ldap" in settings.caller_auth and "ldap" in self.down:
            found.append(Finding(FAILED, "LDAP", f"LDAP unavailable at {settings.ldap_url}: socket connection error while opening: [Errno 111] Connection refused"))
        elif "ldap" in settings.caller_auth:
            found.append(Finding(OK, "LDAP", f"{settings.ldap_url} answers"))
        if "oauth" in settings.caller_auth:
            found.append(Finding(OK, "Sign-in server keys", settings.oauth_issuer))
        return found

    def sign_in(self, settings, user, password):
        self.signed_in.append((user, settings.ldap_user_dn_pattern))
        if self.sign_in_answer:
            raise self.sign_in_answer

    def services(self, settings, user=""):
        found = []

        def answer(service, what):
            self.asked.append((service, user))
            if service in self.says and not user:
                found.append(Finding(FAILED, what, self.says[service]))
            elif service in self.down:
                found.append(Finding(FAILED, what, f"could not reach {what.split()[-1]}: [Errno 111] Connection refused"))
            elif service != "search" and self.password is not None and (self.sent.append(settings.backend_password) or settings.backend_password != self.password):
                found.append(Finding(FAILED, what, getattr(self, "refusal", "HTTP 401: Unauthorized")))
            elif user and service in self.refuses:
                found.append(Finding(FAILED, what, f"{service} does not let 'mcpclient' act for '{user}'"))
            else:
                found.append(Finding(OK, what, f"answers for {user}, runs as {user}" if user else "answers as the server itself, runs as mcpclient"))

        for host in settings.impala_hosts:
            answer("impala", f"Impala {host}:{settings.impala_port}")
        if settings.ranger_url:
            answer("ranger", "Ranger " + settings.ranger_url.split("//")[1])
        if settings.atlas_url:
            answer("atlas", "Atlas " + settings.atlas_url.split("//")[1])
        for address in (settings.semantic_search_url, settings.semantic_search_token_url):
            if address:
                answer("search", "Semantic Search " + address.split("//")[1].split("/")[0])
        return found


@pytest.fixture(scope="session")
def authority(tmp_path_factory) -> str:
    """The certificate of a cluster's authority, as PEM."""
    certificate, _ = a_certificate(tmp_path_factory.mktemp("authority"), "cluster-ca")
    return Path(certificate).read_text()


@pytest.fixture
def home(tmp_path, authority):
    """A server laid out as the bundle leaves it: the example for a settings file, a keytab and the cluster's certificates."""
    for folder in ("conf/mcp", "secrets"):
        (tmp_path / folder).mkdir(parents=True)
    shutil.copy(EXAMPLE, tmp_path / "conf/mcp/cloudera-mcp.env")
    (tmp_path / "secrets/mcpclient.keytab").write_bytes(b"keys")
    (tmp_path / "conf/ca-bundle.pem").write_text(authority)
    return tmp_path


def run(path, answers, made=None, language="en", secrets=()):
    """The wizard with these answers typed in. Returns its exit code, everything it showed (`text` line by line as it
    was shown, `said` as sentences, whichever lines a long one was folded onto), and the cluster it asked. Without a
    path the wizard finds the settings file itself."""
    made, typed, hidden, shown = made or Made(), iter(answers), iter(secrets), []

    def read(prompt):
        shown.append(prompt)
        try:
            return next(typed)
        except StopIteration:
            raise EOFError from None

    def read_secret(prompt):
        shown.append(prompt)
        return next(hidden)

    where = ["--env-file", str(path)] if path else []
    code = flow.main([*where, "--lang", language], read=read, read_secret=read_secret, write=shown.append, cluster=made)
    assert made.closed
    return SimpleNamespace(code=code, text="\n".join(shown), said=" ".join("\n".join(shown).split()), made=made, left=list(typed))


def settings_in(path) -> Settings:
    """What a server started with this file reads."""
    before = dict(os.environ)
    try:
        load_env_file(str(path))
        return Settings()
    finally:
        os.environ.clear()
        os.environ.update(before)


def problems_in(path) -> list:
    """Why a server started with this file would refuse to start: nothing when it would start. Asked while the file is
    what the server reads, as the check also looks for names that are not settings any more."""
    before = dict(os.environ)
    try:
        load_env_file(str(path))
        return Settings().check()
    finally:
        os.environ.clear()
        os.environ.update(before)


def server_reads(path) -> dict:
    """What the server's own reader takes from a settings file, name by name."""
    before = dict(os.environ)
    try:
        os.environ.clear()
        load_env_file(str(path))
        return dict(os.environ)
    finally:
        os.environ.clear()
        os.environ.update(before)


def a_certificate(folder: Path, name: str) -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
                   .sign(key, hashes.SHA256()))
    (folder / f"{name}.crt").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    (folder / f"{name}.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    return str(folder / f"{name}.crt"), str(folder / f"{name}.key")


# ── the sentences ───────────────────────────────────────────────────────────────────────────
def fields_of(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_every_sentence_is_there_in_both_languages_with_the_same_words_to_fill_in():
    fields = fields_of
    for key, sentence in TEXTS.items():
        assert set(sentence) == set(LANGUAGES), key
        assert fields(sentence["en"]) == fields(sentence["ko"]), key


def test_every_sentence_the_code_asks_for_exists():
    import re
    code = "".join(path.read_text() for path in SOURCE.glob("*.py") if path.name != "texts.py")
    plain = set(re.findall(r'(?:say|ask|yes|choose|choose_many|secret|needed|file|port|address|url|words|step)\((?:\d+, )?"([a-z_.]+)"', code))
    assert len(plain) > 60 and not plain - set(TEXTS), sorted(plain - set(TEXTS))
    for made_up in ("advice.{}", "failed.{}", "request.{}.title", "request.{}.todo"):
        kinds = {"advice.{}": ("reach", "certificate", "name", "absent", "identity", "password", "account", "other"), "failed.{}": ("again", "keep", "skip", "password")}.get(
            made_up, ("identity", "password", "account", "reach", "certificate", "name", "absent", "other", "delegation.impala", "delegation.ranger", "delegation.atlas"))
        assert not [kind for kind in kinds if made_up.format(kind) not in TEXTS]


# ── the settings file ───────────────────────────────────────────────────────────────────────
def test_a_setting_is_changed_on_its_own_line_and_the_rest_of_the_file_stays():
    text = "# Serving\nMCP_HOST=127.0.0.1    # 0.0.0.0 for remote clients\n# MCP_TLS_CERT=/x/server.crt\nQUERY_MAX_LIMIT=9999   # ours\nLDAP_URL=ldaps://<ldap-host>:636\n"
    new = envfile.rewrite(text, {"MCP_HOST": "0.0.0.0", "MCP_TLS_CERT": "/opt/tls/server.crt", "LDAP_URL": None, "RANGER_URL": "https://ranger1:6182"})
    assert new.splitlines() == ["# Serving", "MCP_HOST=0.0.0.0   # 0.0.0.0 for remote clients", "MCP_TLS_CERT=/opt/tls/server.crt",
                                "QUERY_MAX_LIMIT=9999   # ours", "# LDAP_URL=ldaps://<ldap-host>:636", "", envfile.ADDED, "RANGER_URL=https://ranger1:6182"]
    assert envfile.values(new) == {"MCP_HOST": "0.0.0.0", "MCP_TLS_CERT": "/opt/tls/server.crt", "QUERY_MAX_LIMIT": "9999", "RANGER_URL": "https://ranger1:6182"}


def test_a_value_a_reader_would_cut_short_is_written_between_quotes():
    new = envfile.rewrite("", {"LDAP_USER_DN_PATTERN": "cn={user},ou=Staff #1,dc=corp,dc=test"})
    assert 'LDAP_USER_DN_PATTERN="cn={user},ou=Staff #1,dc=corp,dc=test"' in new
    assert envfile.values(new)["LDAP_USER_DN_PATTERN"] == "cn={user},ou=Staff #1,dc=corp,dc=test"
    with pytest.raises(ValueError):
        envfile.written("""a "b" 'c' #d""")


def test_a_name_set_twice_is_left_set_once():
    new = envfile.rewrite("# MCP_PORT=8770\nMCP_PORT=9000\nMCP_PORT=9001\n", {"MCP_PORT": "8771"})
    assert new.splitlines() == ["# MCP_PORT=8770", "MCP_PORT=8771", "# MCP_PORT=9001"]


# ── a new site, from the example file to a file the server starts with ──────────────────────
def test_the_answers_of_a_new_site_become_a_file_the_server_starts_with(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    path.chmod(0o640)          # the server's account reads it through the group
    done = run(path, a_site())
    assert done.code == 0 and not done.left, done.text
    settings = settings_in(path)
    assert problems_in(path) == []
    assert (settings.backend_auth, settings.krb_principal, settings.krb_keytab) == ("kerberos", "mcpclient@CORP.TEST", str(home / "secrets/mcpclient.keytab"))
    assert settings.caller_auth == ["knox", "ldap"] and settings.ca_bundle == str(home / "conf/ca-bundle.pem")
    assert settings.knox_jwks_url == "https://knox1.corp.test:8443/gateway/homepage/knoxtoken/api/v1/jwks.json"
    assert (settings.ldap_url, settings.ldap_user_dn_pattern) == ("ldaps://ipa1.corp.test:636", "uid={user},cn=users,cn=accounts,dc=corp,dc=test")
    assert (settings.impala_hosts, settings.impala_port) == (["impala1.corp.test", "impala2.corp.test"], 28000)
    assert (settings.ranger_url, settings.atlas_url) == ("https://ranger1.corp.test:6182", "https://atlas1.corp.test:31443")
    assert (settings.host, settings.port, settings.audit_log) == ("127.0.0.1", 8770, str(home / "log/mcp-audit.jsonl"))
    assert settings.krb_ccache == str(home / "run/krb5cc_mcp") and (home / "log").is_dir() and (home / "run").is_dir()
    assert stat.S_IMODE(path.stat().st_mode) == 0o640          # whoever could read the file still can
    assert "All checks passed." in done.text and not (home / "conf/mcp/cluster-request.txt").exists()


def test_what_the_example_file_writes_as_a_placeholder_is_never_offered_as_an_answer(home):
    done = run(home / "conf/mcp/cloudera-mcp.env", a_site())
    asked = [line for line in done.text.replace(str(home.resolve()), "").splitlines() if line.rstrip().endswith(":")]
    assert len(asked) > 20 and not [line for line in asked if "example" in line.lower().replace("corp.example.com", "") or "<" in line.replace("<user>", "").replace("<domain>", "")]
    assert "[corp.test]" in done.text          # the directory's domain is offered from the realm of the keytab


def test_the_file_as_it_was_is_kept_beside_the_new_one_and_other_lines_stay(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    path.write_text(path.read_text().replace("# QUERY_MAX_LIMIT=5000", "QUERY_MAX_LIMIT=9999   # raised for the analysts"))
    before = path.read_text()
    assert run(path, a_site()).code == 0
    kept = [other for other in path.parent.iterdir() if other.name.endswith(".bak")]
    assert len(kept) == 1 and kept[0].read_text() == before
    now = path.read_text()
    assert "QUERY_MAX_LIMIT=9999   # raised for the analysts" in now and settings_in(path).query_max_limit == 9999
    untouched = [line for line in before.splitlines() if not envfile.LINE.match(line)]
    assert untouched and all(line in now.splitlines() for line in untouched)          # every comment and heading is still there
    assert "KNOX_ISSUER=KNOXSSO" in now and "# OAUTH_ISSUER=" in now


def test_a_way_of_signing_in_that_is_not_chosen_is_switched_off(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    answers = [*BACKEND, *TRUST, "1", "knox1.corp.test", "", *SERVICES, "kim", *SERVING, *FILES, *WRITE]      # Knox tokens only
    done = run(path, answers)
    assert done.code == 0 and not done.left, done.text
    assert settings_in(path).caller_auth == ["knox"]
    assert "# LDAP_URL=ldaps://<ldap-host>:636" in path.read_text() and "LDAP_URL" not in envfile.values(path.read_text())
    assert "(switched off)" not in done.text          # a new site never had it on: there is nothing to tell


def test_a_file_outside_the_standard_layout_is_written_too(tmp_path, authority):
    keytab, bundle = tmp_path / "svc.keytab", tmp_path / "ca.pem"
    keytab.write_bytes(b"keys")
    bundle.write_text(authority)
    path = tmp_path / "mcp.env"
    answers = ["", str(keytab), str(bundle), *CALLERS, *SERVICES, "kim", *SERVING, *WRITE]      # no question about log/ and run/
    done = run(path, answers)
    assert done.code == 0 and not done.left, done.text
    assert path.read_text().startswith("# cloudera-mcp settings, written by cloudera-mcp setup.") and problems_in(path) == []
    assert stat.S_IMODE(path.stat().st_mode) == 0o600          # a new file is its owner's only
    assert "AUDIT_LOG" not in envfile.values(path.read_text())


# ── what the cluster lacks ──────────────────────────────────────────────────────────────────
def test_a_cluster_that_does_not_let_the_server_act_for_a_user_gets_a_request_with_this_sites_names(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    done = run(path, a_site(), Made(refuses={"impala", "ranger", "atlas"}))
    assert done.code == 1 and problems_in(path) == []          # the file is written all the same
    sheet = (home / "conf/mcp/cluster-request.txt").read_text()
    assert sheet in done.text
    assert "authorized_proxy_user_config" in sheet and "mcpclient=<the users of this server" in sheet
    assert "ranger.proxyuser.mcpclient.hosts=*" in sheet and "atlas.proxyuser.mcpclient.groups=" in sheet
    assert sheet.count("(kim)") == 3 and "The server's account: mcpclient@CORP.TEST" in sheet
    assert [line[:2] for line in sheet.splitlines() if line[:1].isdigit()] == ["1.", "2.", "3."]      # one request a service, not one a coordinator
    assert f"cloudera-mcp setup --env-file {path}" in sheet


def test_a_service_that_does_not_answer_is_not_put_down_to_the_proxy_user_setting(home):
    answers = [*BACKEND, *TRUST, *CALLERS, "", "impala1.corp.test,impala2.corp.test", "", "", "ranger1.corp.test", "", "atlas1.corp.test",
               "2", "", "kim", *SERVING, *FILES, *WRITE]          # 2: keep the address of the Atlas that is down
    done = run(home / "conf/mcp/cloudera-mcp.env", answers, Made(down={"atlas"}))
    assert done.code == 1 and not done.left, done.text
    sheet = (home / "conf/mcp/cluster-request.txt").read_text()
    assert "The server could not reach it" in sheet and "Atlas atlas1.corp.test:31443" in sheet and "proxyuser" not in sheet
    assert "Likely cause: the address or port is wrong" in done.text
    assert ("atlas", "") in done.made.asked and ("atlas", "kim") not in done.made.asked          # never asked for the user
    assert "Not allowed yet" not in done.text


def test_a_service_can_be_left_out_when_it_does_not_answer(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    answers = [*BACKEND, *TRUST, *CALLERS, "", "impala1.corp.test", "", "", "ranger1.corp.test", "", "atlas1.corp.test",
               "3", "", "kim", *SERVING, *FILES, *WRITE]          # 3: leave Atlas out
    done = run(path, answers, Made(down={"atlas"}))
    assert done.code == 0 and settings_in(path).atlas_url == "" and "# ATLAS_URL=" in path.read_text()


def test_without_a_user_name_the_delegation_is_said_to_be_untried(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    done = run(path, a_site(user=""), Made(refuses={"impala"}))
    assert done.code == 0 and "Impersonation was not checked" in done.text
    assert {user for _, user in done.made.asked} == {""}
    assert "All checks passed." not in done.text and "The checks that were run passed." in done.text          # not "all": one was not run
    path.with_name("cluster-request.txt").write_text("1. Impala does not allow the server to impersonate users\n")          # of an earlier run
    again = run(path, ["", ""], Made(refuses={"impala"}))          # only checked, and again without a user
    sheet = path.with_name("cluster-request.txt").read_text()
    assert again.code == 0 and "All checks passed." not in again.text
    assert "nothing is left" not in sheet          # what the earlier request said is not called done
    assert "Not checked: whether Impala, Ranger and Atlas let the server act for users (no user name was given)" in sheet


# ── passwords ───────────────────────────────────────────────────────────────────────────────
def test_a_service_accounts_password_goes_to_a_file_of_its_own_and_is_shown_nowhere(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    callers = ["", "knox1.corp.test", "", "ipa1.corp.test", "", "corp.test", ""]          # no keytab to take the directory's domain from
    answers = ["2", "svc_mcp", *TRUST, *callers, *SERVICES, "kim", *SERVING, *FILES, *WRITE]
    done = run(path, answers, secrets=["s3cret-of-the-account"])
    assert done.code == 0 and not done.left, done.text
    kept = home / "secrets/backend-password"
    assert kept.read_text() == "s3cret-of-the-account\n" and stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert "s3cret" not in done.text and "s3cret" not in path.read_text()
    settings = settings_in(path)
    assert (settings.backend_auth, settings.backend_user, settings.backend_password) == ("basic", "svc_mcp", "s3cret-of-the-account")
    assert "KRB_KEYTAB" not in envfile.values(path.read_text()) and "KRB_CCACHE" not in envfile.values(path.read_text())


def test_a_sign_in_the_directory_refuses_is_not_sent_again(home):
    callers = ["", "knox1.corp.test", "", "ipa1.corp.test", "", "", "kim", "2"]      # try kim; refused; 2: keep the rule and go on
    answers = [*BACKEND, *TRUST, *callers, *SERVICES, "kim", *SERVING, *FILES, *WRITE]
    done = run(home / "conf/mcp/cloudera-mcp.env", answers, Made(sign_in=AuthError("LDAP bind failed for kim: invalidCredentials")), secrets=["wrong-pw"])
    assert done.code == 0 and not done.left, done.text
    assert done.made.signed_in == [("kim", "uid={user},cn=users,cn=accounts,dc=corp,dc=test")]
    assert "It was not sent again." in done.text and "wrong-pw" not in done.text


def test_a_directory_that_does_not_answer_is_not_asked_to_sign_anybody_in(home):
    callers = ["", "knox1.corp.test", "", "ipa1.corp.test", "", "", "2"]      # 2: keep the directory's address and go on
    done = run(home / "conf/mcp/cloudera-mcp.env", [*BACKEND, *TRUST, *callers, *SERVICES, "kim", *SERVING, *FILES, *WRITE], Made(down={"ldap"}))
    assert done.code == 1 and not done.left, done.text
    assert "User name to try the sign-in with" not in done.text and done.made.signed_in == []
    assert "The server could not reach it" in (home / "conf/mcp/cluster-request.txt").read_text()


def test_the_account_that_signed_in_is_offered_for_the_delegation(home):
    callers = ["", "knox1.corp.test", "", "ipa1.corp.test", "", "", "lee"]
    answers = [*BACKEND, *TRUST, *callers, *SERVICES, "", *SERVING, *FILES, *WRITE]      # Enter takes lee
    done = run(home / "conf/mcp/cloudera-mcp.env", answers, secrets=["pw"])
    assert done.code == 0 and "[lee]" in done.text and ("impala", "lee") in done.made.asked
    assert "(enter - to skip) [lee]" in done.text          # Enter does not skip here: it takes lee
    answers = [*BACKEND, *TRUST, *callers, *SERVICES, "-", *SERVING, *FILES, *WRITE]
    shutil.copy(EXAMPLE, home / "conf/mcp/cloudera-mcp.env")          # a new site once more
    skipped = run(home / "conf/mcp/cloudera-mcp.env", answers, secrets=["pw"])
    assert skipped.code == 0 and not skipped.left and {user for _, user in skipped.made.asked} == {""}


# ── stopping, and coming back ───────────────────────────────────────────────────────────────
def test_stopping_before_the_end_writes_nothing(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    before = path.read_text()
    done = run(path, [*BACKEND, *TRUST, *CALLERS])          # the terminal closes in the middle of the services
    assert done.code == 130 and "Nothing was written." in done.text
    assert path.read_text() == before and sorted(other.name for other in path.parent.iterdir()) == ["cloudera-mcp.env"]


def test_saying_no_at_the_end_writes_nothing(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    before = path.read_text()
    done = run(path, [*a_site()[:-1], "n"])
    assert done.code == 1 and path.read_text() == before and not (home / "log").exists()


def test_coming_back_after_the_cluster_was_put_right_only_checks(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    assert run(path, a_site(), Made(refuses={"ranger"})).code == 1
    written = path.read_text()
    done = run(path, ["", "kim"])          # check only; for kim
    assert done.code == 0 and "This file already has settings the server can start with." in done.text
    assert path.read_text() == written and len([other for other in path.parent.iterdir() if other.name.endswith(".bak")]) == 1
    assert ("ranger", "kim") in done.made.asked
    sheet = (home / "conf/mcp/cluster-request.txt").read_text()          # the request of the run before does not stay as it was
    assert "nothing is left to do on the cluster's side" in sheet and "proxyuser" not in sheet and "was replaced with this result" in done.text


def test_going_through_the_questions_again_offers_what_the_file_holds(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    assert run(path, a_site()).code == 0
    first = envfile.values(path.read_text())
    again = ["2", "", "", "", "", "", "", "", "", "", "",          # ask again; Kerberos; keytab; bundle; Knox and LDAP; address; topology; directory; FreeIPA; domain; no sign-in
             "", "", "", "", "", "", "", "",                      # Impala, its hosts and port; Ranger; Atlas; no Semantic Search
             "kim", "", "", ""]                                   # the user; port; this machine only; write (log/ and run/ are set already)
    done = run(path, again)
    assert done.code == 0 and not done.left, done.text
    assert envfile.values(path.read_text()) == first
    assert "[impala1.corp.test,impala2.corp.test]" in done.text and "[https://ranger1.corp.test:6182]" in done.text and "[knox1.corp.test:8443]" in done.text


def test_the_questions_come_in_korean_and_write_the_same_file(home, tmp_path_factory):
    other = tmp_path_factory.mktemp("english")
    shutil.copytree(home, other, dirs_exist_ok=True)
    korean = run(home / "conf/mcp/cloudera-mcp.env", a_site(), Made(refuses={"impala"}), language="ko")
    english = run(other / "conf/mcp/cloudera-mcp.env", a_site(), Made(refuses={"impala"}))
    assert korean.code == english.code == 1
    assert "Impala를 쓰나요?" in korean.text and "Impala가 서버의 사용자 대리(impersonation)를 허용하지 않습니다" in korean.text
    assert "mcpclient=<이 서버를 쓸 사용자들" in (home / "conf/mcp/cluster-request.txt").read_text()
    def same(path):
        return {name: value.replace(str(path.parents[2]), "") for name, value in envfile.values(path.read_text()).items()}
    assert same(home / "conf/mcp/cloudera-mcp.env") == same(other / "conf/mcp/cloudera-mcp.env")


def test_the_language_is_asked_for_when_it_is_not_named(home):
    typed, shown = iter(["2"]), []
    def read(prompt):
        shown.append(prompt)
        try:
            return next(typed)
        except StopIteration:          # the terminal closes after the language
            raise EOFError from None
    code = flow.main(["--env-file", str(home / "conf/mcp/cloudera-mcp.env")], read=read, write=shown.append, cluster=Made())
    assert code == 130 and "Language / 언어" in shown and "멈췄습니다. 쓴 것은 없습니다." in shown


# ── remote clients ──────────────────────────────────────────────────────────────────────────
def test_a_certificate_is_only_taken_with_the_key_that_belongs_to_it(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    certificate, key = a_certificate(home / "secrets", "mcp")
    _, another_key = a_certificate(home / "secrets", "other")
    serving = ["8771", "y", certificate, another_key, certificate, key]
    done = run(path, [*BACKEND, *TRUST, *CALLERS, *SERVICES, "kim", *serving, *FILES, *WRITE])
    assert done.code == 0 and not done.left, done.text
    assert "The certificate and the key cannot be used together" in done.text
    settings = settings_in(path)
    assert (settings.host, settings.port, settings.tls_cert, settings.tls_key) == ("0.0.0.0", 8771, certificate, key)


def test_passwords_over_a_network_without_tls_are_warned_about(home):
    done = run(home / "conf/mcp/cloudera-mcp.env", [*BACKEND, *TRUST, *CALLERS, *SERVICES, "kim", "", "y", "-", *FILES, *WRITE])
    assert done.code == 0 and "the passwords users sign in with cross the network unencrypted" in done.said


# ── the parts underneath ────────────────────────────────────────────────────────────────────
def test_settings_are_read_as_a_server_started_from_the_file_would_read_them(monkeypatch):
    monkeypatch.setenv("RANGER_URL", "https://exported-in-this-shell:6182")
    monkeypatch.setenv("UNRELATED", "stays")
    before = dict(os.environ)
    settings = flow.settings_of({"BACKEND_AUTH": "basic", "ATLAS_URL": "https://atlas1:31443"}, set(flow.MANAGED))
    assert (settings.backend_auth, settings.atlas_url, settings.ranger_url) == ("basic", "https://atlas1:31443", "")
    assert dict(os.environ) == before


def test_a_refusal_is_read_for_the_kind_of_trouble_it_is():
    assert flow.reason("could not reach atlas1:31443: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed") == "certificate"
    assert flow.reason("could not reach ranger1:6182: [Errno 111] Connection refused") == "reach"
    assert flow.reason("ranger1:6182 did not answer within 30 seconds") == "reach"
    assert flow.reason("kinit failed for mcpclient@CORP.TEST with /x/mcp.keytab: Client not found in Kerberos database") == "identity"
    assert flow.reason("no Kerberos ticket for the service HTTP/atlas1: Server not found in Kerberos database") == "name"          # no such service at that name
    assert flow.reason("Atlas ran the request as 'mcpclient', not as kim") == "other"


def test_the_accounts_of_a_keytab_are_read_from_what_klist_prints(monkeypatch):
    mit = ("Keytab name: FILE:/x/mcp.keytab\nKVNO Timestamp           Principal\n---- ------------------- ------\n"
           "   2 12/24/2026 10:00:00 mcpclient@CORP.TEST\n   2 12/24/2026 10:00:00 mcpclient@CORP.TEST\n   1 12/24/2026 10:00:00 HTTP/mcp1.corp.test@CORP.TEST\n")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=mit, stderr=""))
    assert cluster_module.Cluster().principals("/x/mcp.keytab") == ["mcpclient@CORP.TEST", "HTTP/mcp1.corp.test@CORP.TEST"]
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="klist: Key table file not found"))
    assert cluster_module.Cluster().principals("/x/none.keytab") == []

    def no_klist(*args, **kwargs):
        raise FileNotFoundError("klist")
    monkeypatch.setattr(subprocess, "run", no_klist)
    assert cluster_module.Cluster().principals("/x/mcp.keytab") == []


def test_the_cluster_is_asked_through_the_same_code_as_the_check(monkeypatch):
    """One service at a time, as the server itself and then for a user: each line is one `--check` would print."""
    impala, rest = Coordinators(delegates=False), Rest(honours_do_as=False)
    monkeypatch.setattr(cluster_module, "Impala", lambda settings, kerberos: impala)
    monkeypatch.setattr(cluster_module, "ClusterHttp", lambda settings, kerberos: rest)
    asking = cluster_module.Cluster()
    basic = {"BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw"}
    known = set(flow.MANAGED) | {"BACKEND_PASSWORD"}
    only_impala = flow.settings_of({**basic, "IMPALA_HOSTS": "impala1.example"}, known)
    assert asking.ticket(only_impala) == []          # no Kerberos: nothing to get a ticket for
    assert [(finding.state, finding.what) for finding in asking.services(only_impala)] == [(OK, "Impala impala1.example:28000")]
    refused = asking.services(only_impala, "kim")
    assert [(finding.state, finding.what) for finding in refused] == [(FAILED, "Impala impala1.example:28000")] and "not authorized to delegate" in refused[0].detail
    only_ranger = flow.settings_of({**basic, "RANGER_URL": "https://ranger.example:6182"}, known)
    assert [(finding.state, finding.what) for finding in asking.services(only_ranger)] == [(OK, "Ranger ranger.example:6182")]
    assert "does not honour doAs" in asking.services(only_ranger, "kim")[0].detail
    assert impala.asked == [("impala1.example", ""), ("impala1.example", "kim")]


def test_the_servers_ticket_is_taken_apart_from_the_ticket_of_a_server_that_is_running(monkeypatch, tmp_path):
    """In a folder of the wizard's own: not the running server's cache, and not the home of whoever runs the wizard,
    which the service account of the install guide cannot write."""
    locked = tmp_path / "home"
    locked.mkdir(mode=0o500)
    monkeypatch.setenv("HOME", str(locked))
    monkeypatch.setenv("KRB5CCNAME", "FILE:/somewhere/else")
    ran = []

    def kinit(command, **kwargs):
        ran.append(command)
        return SimpleNamespace(returncode=0 if command[2] == "/x/mcp.keytab" else 1, stdout="", stderr="kinit: Client not found in Kerberos database")
    monkeypatch.setattr(subprocess, "run", kinit)
    kerberos = {"BACKEND_AUTH": "kerberos", "KRB_PRINCIPAL": "mcpclient@CORP.TEST", "KRB_CCACHE": str(tmp_path / "krb5cc_mcp")}
    asking = cluster_module.Cluster()
    found = asking.ticket(flow.settings_of({**kerberos, "KRB_KEYTAB": "/x/mcp.keytab"}, set(flow.MANAGED)))
    assert [(finding.state, finding.what) for finding in found] == [(OK, "Kerberos")]
    cache = Path(os.environ["KRB5CCNAME"].removeprefix("FILE:"))
    assert ran == [["kinit", "-kt", "/x/mcp.keytab", "mcpclient@CORP.TEST"]]
    assert tmp_path not in cache.parents and cache.parent.is_dir() and stat.S_IMODE(cache.parent.stat().st_mode) == 0o700
    found = asking.ticket(flow.settings_of({**kerberos, "KRB_KEYTAB": "/x/other.keytab"}, set(flow.MANAGED)))
    assert [(finding.state, finding.what) for finding in found] == [(FAILED, "Kerberos")] and "Client not found in Kerberos database" in found[0].detail
    assert flow.reason(found[0].detail) == "identity"
    without_a_place = {name: value for name, value in kerberos.items() if name != "KRB_CCACHE"}          # as in the questions, before step 7
    found = asking.ticket(flow.settings_of({**without_a_place, "KRB_KEYTAB": "/x/mcp.keytab"}, set(flow.MANAGED)))
    assert [(finding.state, finding.what) for finding in found] == [(OK, "Kerberos")] and list(locked.iterdir()) == []
    asking.close()
    assert not cache.parent.exists()


def test_the_callers_keys_are_read_as_the_server_reads_them(jwks_file):
    settings = flow.settings_of({"CALLER_AUTH": "knox", "KNOX_JWKS_FILE": jwks_file, "BACKEND_AUTH": "basic"}, set(flow.MANAGED) | {"KNOX_JWKS_FILE"})
    found = cluster_module.Cluster().callers(settings)
    assert [tuple(finding) for finding in found] == [(OK, "Knox signing keys", "key ids: test-key")]


def test_knoxs_signing_keys_are_looked_for_under_the_usual_topologies(monkeypatch):
    asked = []

    def get(address, **how):
        asked.append((address, how["verify"]))
        if "knox-down" in address:
            raise cluster_module.requests.ConnectionError("refused")
        return SimpleNamespace(status_code=200, text='{"keys": [{"kid": "3f8a"}]}') if "/kt-kerberos/" in address else SimpleNamespace(status_code=404, text="")
    monkeypatch.setattr(cluster_module.requests, "get", get)
    assert cluster_module.Cluster().knox_topologies("knox1.corp.test:8443", "/x/ca.pem") == {"kt-kerberos": frozenset({'{"kid": "3f8a"}'})}
    assert asked[0] == ("https://knox1.corp.test:8443/gateway/homepage/knoxtoken/api/v1/jwks.json", "/x/ca.pem") and len(asked) == 3
    assert cluster_module.Cluster().knox_topologies("knox-down:8443", "") is None and len(asked) == 4          # one try at an address that does not answer


# ── what an independent review found (2026-12-30): each case is one a site could meet ─────────
BASIC_CALLERS = ["", "knox1.corp.test", "", "ipa1.corp.test", "", "corp.test", ""]          # no keytab to take the directory's domain from


def test_a_file_with_settings_of_an_older_version_is_not_called_good(home):
    """The server refuses to start while a renamed or removed setting is still set. The wizard says so too."""
    path = home / "conf/mcp/cloudera-mcp.env"
    path.write_text(path.read_text() + "IMPALA_TIMEOUT=60\nSMALL_COUNT_MIN=5\n")
    done = run(path, a_site())
    assert done.code == 2 and "IMPALA_TIMEOUT is now called IMPALA_TIMEOUT_SECONDS" in done.text and "SMALL_COUNT_MIN is no longer read" in done.text
    assert "settings from an older version" in done.text and "All checks passed." not in done.text
    assert problems_in(path) != []
    again = run(path, [])
    assert "This file already has settings the server can start with." not in again.text


def test_a_setting_of_an_older_version_exported_in_this_shell_does_not_count(home, monkeypatch):
    monkeypatch.setenv("IMPALA_TIMEOUT", "60")          # not in the file: a server started from the file never sees it
    assert run(home / "conf/mcp/cloudera-mcp.env", a_site()).code == 0


def test_a_wrong_password_of_the_service_account_is_sent_once_and_can_be_typed_again(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    services = ["", "impala1.corp.test,impala2.corp.test", "", "",          # refused at the first coordinator; Enter: type it again
                "", "", *SERVICES[3:]]                                      # the same hosts and port; then Ranger, Atlas, no Semantic Search
    answers = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, *services, "kim", *SERVING, *FILES, *WRITE]
    done = run(path, answers, Made(password="right-one"), secrets=["wrong-one", "right-one"])
    assert done.code == 0 and not done.left, done.text
    assert done.made.sent.count("wrong-one") == 1 and done.made.sent[0] == "wrong-one"          # one address, one time
    assert "This password will not be sent again." in done.text and "keytab" not in done.text.split("[4/8]")[1].split("[5/8]")[0]
    assert (home / "secrets/backend-password").read_text() == "right-one\n" and "wrong-one" not in done.text and "right-one" not in done.text


def test_a_refused_password_that_is_kept_is_sent_to_no_other_service(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    services = ["", "impala1.corp.test,impala2.corp.test", "", "3",          # refused; 3: keep the answer and go on
                "", "ranger1.corp.test", "2", "", "atlas1.corp.test", "2", ""]          # not asked; 2: keep. No Semantic Search
    answers = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, *services, *SERVING, *FILES, *WRITE]          # no user is asked for: nothing to try
    done = run(path, answers, Made(password="right-one"), secrets=["wrong-one"])
    assert done.code == 1 and not done.left, done.text
    assert done.made.sent == ["wrong-one"]          # in the questions and in the check at the end together
    sheet = (home / "conf/mcp/cluster-request.txt").read_text()
    assert "A service did not accept the service account's sign-in" in sheet and "svc_mcp" in sheet and "keytab" not in sheet
    assert "Checked: Impala impala1.corp.test:28000" in sheet and "Response: HTTP 401: Unauthorized" in sheet          # what refused it, though that was in the questions
    assert problems_in(path) == [] and "wrong-one" not in done.text + sheet


def test_a_keytab_the_realm_refuses_is_not_tried_again_at_every_service(home):
    answers = ["", "", "2", *TRUST, *CALLERS,          # 2: keep the keytab and go on
               "", "impala1.corp.test", "", "", "ranger1.corp.test", "", "atlas1.corp.test", "", *SERVING, *FILES, *WRITE]
    done = run(home / "conf/mcp/cloudera-mcp.env", answers, Made(no_ticket=True))
    assert done.code == 1 and not done.left, done.text
    assert done.made.asked == [] and done.made.tickets == 2          # at the question, and once in the check at the end
    assert "The server's account could not sign in" in (home / "conf/mcp/cluster-request.txt").read_text()


def test_an_address_written_with_its_scheme_keeps_the_port_that_scheme_means(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    callers = ["", "https://knox1.corp.test/gateway/homepage", "", "ldap://ipa1.corp.test", "", "", ""]
    services = ["", "impala1.corp.test", "", "", "ranger1.corp.test:6183", "", "https://atlas1.corp.test", ""]
    done = run(path, [*BACKEND, *TRUST, *callers, *services, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and not done.left, done.text
    settings = settings_in(path)
    assert settings.ldap_url == "ldap://ipa1.corp.test" and "sends passwords over the network unencrypted" in done.text
    assert (settings.ranger_url, settings.atlas_url) == ("https://ranger1.corp.test:6183", "https://atlas1.corp.test")
    assert settings.knox_jwks_url == "https://knox1.corp.test:443/gateway/homepage/knoxtoken/api/v1/jwks.json"
    again = run(path, ["2", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "kim", "", "", ""])
    assert again.code == 0 and not again.left and settings_in(path).ldap_url == "ldap://ipa1.corp.test"          # Enter on it changes nothing


def test_an_address_that_cannot_be_one_is_asked_for_again(home):
    callers = ["", "knox..corp.test", "knox1.corp.test:99999", "knox1.corp.test", "", "ipa1.corp.test", "", "", ""]
    done = run(home / "conf/mcp/cloudera-mcp.env", [*BACKEND, *TRUST, *callers, *SERVICES, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and not done.left and done.text.count("Enter a host name, or host:port.") == 2
    assert cluster_module.Cluster().knox_topologies("knox..corp.test:8443", "") is None          # nothing is raised for it either


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_the_settings_file_is_left_as_it_was_when_the_password_file_cannot_be_written(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    before = path.read_text()
    (home / "secrets").chmod(0o500)
    try:          # said before the password is asked for, and not after every question (it was: 23 answers, then an error)
        done = run(path, ["2", "svc_mcp", "n"])
    finally:
        (home / "secrets").chmod(0o700)
    assert done.code == 2 and f"This account cannot write here: {home / 'secrets'}" in done.text and "Nothing was written." in done.text
    assert "Its password" not in done.text and done.made.sent == [] and "already written" not in done.text
    assert path.read_text() == before and sorted(other.name for other in path.parent.iterdir()) == ["cloudera-mcp.env"]

    def answers():          # the folder is put right from another terminal, and the wizard goes on from where it was
        yield from ["2", "svc_mcp"]
        (home / "secrets").chmod(0o700)
        yield from ["", *TRUST, *BASIC_CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE]
    (home / "secrets").chmod(0o500)
    try:
        done = run(path, answers(), secrets=["s3cret"])
    finally:
        (home / "secrets").chmod(0o700)
    assert done.code == 0 and not done.left and "Check it again?" in done.text and (home / "secrets/backend-password").read_text() == "s3cret\n"


def test_the_file_is_read_as_the_server_reads_it(tmp_path):
    text = ("  MCP_PORT=9000\nIMPALA_HOSTS = h1,h2   # ours\n\tATLAS_URL\t=\thttps://a1:31443  \n# RANGER_URL=https://off:6182\n#  IMPALA_PORT=1\n"
            "   # NOTE = a sentence\nQUERY_MAX_LIMIT='70' # quoted\nLDAP_URL=ldaps://x:636#top\nMCP_PORT=9001\nnot a setting\n")
    path = tmp_path / "hand-written.env"
    path.write_text(text)
    assert envfile.values(text) == server_reads(path) and envfile.values(text)["IMPALA_HOSTS"] == "h1,h2"
    path.write_text(envfile.rewrite(text, {"MCP_PORT": "8771", "IMPALA_HOSTS": "new1", "ATLAS_URL": None, "RANGER_URL": "https://r1:6182"}))
    reads = server_reads(path)          # what the wizard wrote is what the server takes: no line before it wins
    assert (reads["MCP_PORT"], reads["IMPALA_HOSTS"], reads["RANGER_URL"], "ATLAS_URL" in reads) == ("8771", "new1", "https://r1:6182", False)
    assert envfile.values(path.read_text()) == reads and "   # NOTE = a sentence" in path.read_text() and envfile.ADDED not in path.read_text()


def test_a_file_is_never_written_through_a_link_somebody_left(tmp_path):
    """Run by root in a folder the service account owns, a link at the place or at a name to guess must not lead out."""
    theirs = tmp_path / "theirs"
    theirs.write_text("not the wizard's")
    place = tmp_path / "conf" / "mcp.env"
    place.parent.mkdir()
    place.symlink_to(theirs)
    (place.parent / "mcp.env.partial").symlink_to(theirs)
    flow.private(place, "MCP_PORT=8770\n")
    assert theirs.read_text() == "not the wizard's" and place.read_text() == "MCP_PORT=8770\n" and not place.is_symlink()
    assert stat.S_IMODE(place.stat().st_mode) == 0o600 and sorted(other.name for other in place.parent.iterdir()) == ["mcp.env", "mcp.env.partial"]


def test_a_settings_file_that_is_a_link_is_not_written(home, tmp_path_factory):
    path = home / "conf/mcp/cloudera-mcp.env"
    link = tmp_path_factory.mktemp("etc") / "cloudera-mcp.env"
    link.symlink_to(path)
    before = path.read_text()
    done = run(link, a_site())
    assert done.code == 2 and "This path is a link" in done.text and str(path) in done.text and len(done.left) == len(a_site())
    assert link.is_symlink() and path.read_text() == before


def test_a_bundle_the_tls_library_cannot_load_is_asked_for_again(home):
    request = home / "conf/request.pem"
    request.write_text("-----BEGIN CERTIFICATE REQUEST-----\nMIIB\n-----END CERTIFICATE REQUEST-----\n")
    done = run(home / "conf/mcp/cloudera-mcp.env", [*BACKEND, str(request), "", *CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and not done.left and "It cannot be loaded as a CA bundle (PEM)" in done.text
    assert "Certificates in the file: 1" in done.text
    # and where one gets as far as a question to the cluster, the answer is a line and the wizard goes on
    settings = flow.settings_of({"CALLER_AUTH": "knox", "KNOX_JWKS_URL": "https://knox1.corp.test:8443/gateway/homepage/knoxtoken/api/v1/jwks.json",
                                 "CA_BUNDLE": str(request), "BACKEND_AUTH": "basic"}, set(flow.MANAGED))
    found = cluster_module.Cluster().callers(settings)
    assert found and all(finding.state == FAILED for finding in found)


def test_the_file_named_in_the_environment_gives_whole_paths(home, monkeypatch):
    monkeypatch.chdir(home)
    monkeypatch.setenv("CLOUDERA_MCP_ENV_FILE", "conf/mcp/cloudera-mcp.env")
    assert flow.default_path() == home / "conf/mcp/cloudera-mcp.env"
    done = run(None, a_site())
    assert done.code == 0 and not done.left, done.text
    settings = settings_in(home / "conf/mcp/cloudera-mcp.env")
    assert (settings.audit_log, settings.krb_ccache, settings.krb_keytab) == (str(home / "log/mcp-audit.jsonl"), str(home / "run/krb5cc_mcp"), str(home / "secrets/mcpclient.keytab"))


def test_a_file_given_through_a_link_is_written_as_the_link(home):
    """A certificate that is renewed, a keytab that is rotated: the link is what keeps pointing at the one in use."""
    path = home / "conf/mcp/cloudera-mcp.env"
    certificate, key = a_certificate(home / "secrets", "mcp-2026")
    (home / "live").mkdir()
    for link, file in (("fullchain.pem", certificate), ("privkey.pem", key), ("mcp.keytab", home / "secrets/mcpclient.keytab"), ("ca.pem", home / "conf/ca-bundle.pem")):
        (home / "live" / link).symlink_to(file)
    answers = ["", str(home / "live/mcp.keytab"), str(home / "live/ca.pem"), *CALLERS, *SERVICES, "kim", "", "y", str(home / "live/fullchain.pem"), str(home / "live/privkey.pem"), *FILES, *WRITE]
    done = run(path, answers)
    assert done.code == 0 and not done.left, done.text
    settings = settings_in(path)
    assert (settings.tls_cert, settings.tls_key) == (str(home / "live/fullchain.pem"), str(home / "live/privkey.pem"))
    assert (settings.krb_keytab, settings.ca_bundle) == (str(home / "live/mcp.keytab"), str(home / "live/ca.pem"))


def test_this_servers_address_for_a_sign_in_server_is_asked_once_the_port_is_known(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    callers = ["3", "https://login.corp.test/realms/corp", "corp.test"]          # a sign-in server only
    answers = [*BACKEND, *TRUST, *callers, *SERVICES[:-1], "kim", "9443", "", "", *FILES, *WRITE]          # Enter takes the address offered
    done = run(path, answers)
    assert done.code == 0 and not done.left, done.text
    settings = settings_in(path)
    assert settings.port == 9443 and settings.public_url.startswith("https://") and settings.public_url.endswith(":9443") and problems_in(path) == []
    assert done.text.index("[6/8]") < done.text.index("This server's address as clients will enter it")
    again = ["2", "", "", "", "", "", "", "", "", "", "", "", "", "", "kim", "9444", "", "", ""]          # the port is changed; Enter at the address
    done = run(path, again)
    assert done.code == 0 and not done.left, done.text
    assert settings_in(path).port == 9444 and settings_in(path).public_url == settings.public_url.replace(":9443", ":9444")


def test_the_words_the_example_file_writes_are_the_only_ones_taken_for_placeholders():
    example = envfile.values(EXAMPLE.read_text())
    asked = {name: value for name, value in example.items() if name in flow.MANAGED}
    assert {name: value for name, value in asked.items() if "example" in value.lower()} == flow.EXAMPLE_VALUES
    assert any(flow.ANGLE.search(value) for value in asked.values())          # which is how a file is known to be the example still


def test_a_site_whose_own_names_read_like_the_example_keeps_them(home):
    """A lab with the realm EXAMPLE.COM: once the file is the site's own, none of its values is a placeholder."""
    path = home / "conf/mcp/cloudera-mcp.env"
    callers = ["1,2,3", "knox1.example.com", "", "ipa1.example.com", "", "", "", "https://login.example.com/realms/corp", "example.com"]
    services = ["", "impala1.example.com,impala2.example.com", "", "", "ranger1.example.com", "", "atlas1.example.com", ""]
    answers = [*BACKEND, *TRUST, *callers, *services, "kim", "", "", "https://mcp.example.com:8770", *FILES, *WRITE]
    done = run(path, answers, Made(principals=("mcpclient@EXAMPLE.COM",)))
    assert done.code == 0 and not done.left, done.text
    first = envfile.values(path.read_text())
    assert (first["KRB_PRINCIPAL"], first["IMPALA_HOSTS"], first["LDAP_USER_DN_PATTERN"]) == tuple(flow.EXAMPLE_VALUES[name] for name in ("KRB_PRINCIPAL", "IMPALA_HOSTS", "LDAP_USER_DN_PATTERN"))
    done = run(path, ["", "kim"], Made(principals=("mcpclient@EXAMPLE.COM",)))
    assert done.code == 0 and "This file already has settings the server can start with." in done.text
    again = ["2", "", "", "", "1,2", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "kim", "", "", ""]          # without the sign-in server now
    done = run(path, again, Made(principals=("mcpclient@EXAMPLE.COM",)))
    assert done.code == 0 and not done.left, done.text
    assert "[impala1.example.com,impala2.example.com]" in done.text and "[example.com]" in done.text
    now = envfile.values(path.read_text())
    assert now["MCP_PUBLIC_URL"] == "https://mcp.example.com:8770" and "OAUTH_ISSUER" not in now          # set by the site, not asked about this time: it stays
    assert {name: value for name, value in now.items() if name not in ("CALLER_AUTH",)} == {name: value for name, value in first.items() if name not in ("CALLER_AUTH", "OAUTH_ISSUER", "OAUTH_USER_DOMAINS")}


def test_a_directorys_domain_is_taken_in_either_way_of_writing_it(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    callers = ["", "knox1.corp.test", "", "ipa1.corp.test", "", "corp test", "dc=corp, dc=test", ""]          # not a domain; then the directory's own form
    done = run(path, [*BACKEND, *TRUST, *callers, *SERVICES, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and not done.left, done.text
    assert settings_in(path).ldap_user_dn_pattern == "uid={user},cn=users,cn=accounts,dc=corp,dc=test"
    assert "Enter the domain as names separated by dots" in done.text


def test_an_address_of_knoxs_keys_that_somebody_wrote_out_can_stay(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    own = "https://knox1.corp.test:8443/gateway/sso-tokens/api/keys.json"
    path.write_text(path.read_text().replace("https://<knox-host>:8443/gateway/<topology>/knoxtoken/api/v1/jwks.json", own))
    callers = ["", "", "ipa1.corp.test", "", "", ""]          # Knox and LDAP; keep the address; then the directory
    # With a setting of the site's own in the file, the paths in it are the site's too, the example's among them (in
    # the standard layout they are where a site's files are): said when they are not there, and another path is typed.
    files = ["", str(home / "secrets/mcpclient.keytab"), str(home / "conf/ca-bundle.pem")]
    done = run(path, [*files, *callers, *SERVICES, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and not done.left, done.text
    assert settings_in(path).knox_jwks_url == own
    for name in ("KRB_KEYTAB", "CA_BUNDLE"):
        assert f"The file the settings name is gone, or this account cannot read it: {flow.EXAMPLE_PATHS[name]}" in done.text


def test_a_server_that_does_not_act_for_users_is_not_asked_for_a_user(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    path.write_text(path.read_text().replace("IMPERSONATE=true", "IMPERSONATE=false"))
    done = run(path, [*BACKEND, *TRUST, *CALLERS, *SERVICES, *SERVING, *FILES, *WRITE], Made(refuses={"impala"}))
    assert done.code == 0 and not done.left, done.text
    assert "this server does not act for users" in done.said and "Impersonation was not checked" not in done.text
    assert {user for _, user in done.made.asked} == {""}


def test_a_line_the_server_cannot_read_is_named_before_any_question(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    path.write_text(path.read_text().replace("# QUERY_MAX_LIMIT=5000", "QUERY_MAX_LIMIT=many"))
    done = run(path, a_site())
    assert done.code == 2 and "with a value the server cannot read" in done.text and "[1/8]" not in done.text and len(done.left) == len(a_site())


def test_a_request_that_cannot_be_saved_is_still_shown(home):
    (home / "conf/mcp/cluster-request.txt").mkdir()          # something else has the name
    done = run(home / "conf/mcp/cloudera-mcp.env", a_site(), Made(refuses={"ranger"}))
    assert done.code == 1 and "ranger.proxyuser.mcpclient.hosts=*" in done.text and "could not be saved" in done.text
    assert not [other.name for other in (home / "conf/mcp").iterdir() if other.name.startswith("cluster-request.txt.")]


# ── what a second independent review found, of the code as it was put right (2026-12-30) ─────
def test_a_way_of_signing_in_written_in_capitals_is_the_same_way(home):
    """The server lower-cases BACKEND_AUTH. A file that says BASIC is a service account's, with all the care for its password."""
    path = home / "conf/mcp/cloudera-mcp.env"
    answers = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE]
    assert run(path, answers, Made(password="right-one"), secrets=["right-one"]).code == 0
    path.write_text(path.read_text().replace("BACKEND_AUTH=basic", "BACKEND_AUTH=BASIC"))
    (home / "secrets/backend-password").write_text("wrong-one\n")
    done = run(path, ["", "kim"], Made(password="right-one"))          # check only
    assert done.code == 1 and "This file already has settings the server can start with." in done.text
    assert done.made.sent == ["wrong-one"]          # one address, not every coordinator and service at once
    sheet = (home / "conf/mcp/cluster-request.txt").read_text()
    assert "The server's account: svc_mcp" in sheet and "A service did not accept the service account's sign-in" in sheet and "keytab" not in sheet


def test_a_number_with_a_zero_before_it_is_that_number(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    done = run(path, [*BACKEND, *TRUST, "01, 02", *CALLERS[1:], *SERVICES, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and not done.left and settings_in(path).caller_auth == ["knox", "ldap"]


def test_an_address_the_server_would_not_start_with_is_asked_for_again(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    services = [*SERVICES[:-1], "y", "http://knox1.corp.test:8443/gateway/cdp-proxy-api/opensearch", "", ""]          # then Enter takes the https addresses offered
    done = run(path, [*BACKEND, *TRUST, *CALLERS, *services, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and not done.left, done.text
    assert "This address must be https" in done.text and problems_in(path) == []
    settings = settings_in(path)
    assert (settings.semantic_search_url, settings.semantic_search_token_url) == (
        "https://knox1.corp.test:8443/gateway/cdp-proxy-api/opensearch", "https://knox1.corp.test:8443/gateway/cdp-proxy-token/opensearch")


def test_what_the_server_would_refuse_is_said_before_the_file_is_written(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    path.write_text(path.read_text() + "IMPALA_TIMEOUT=60\n")
    before = path.read_text()
    done = run(path, [*a_site()[:-1], "n"])          # and so the person can still say no
    assert done.code == 1 and path.read_text() == before
    assert done.text.index("IMPALA_TIMEOUT is now called IMPALA_TIMEOUT_SECONDS") < done.text.index("Write " + str(path))
    assert "The server would not start with this file as it is" in done.text
    fine = run(home / "conf/mcp/cloudera-mcp.env", [*a_site()[:-1], "n"]) if path.write_text(before.replace("IMPALA_TIMEOUT=60\n", "")) else None
    assert fine and "would not start" not in fine.text          # the password file and the log folder to come are not held against it


def test_a_setting_left_empty_is_read_as_empty_not_as_its_default(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    assert run(path, a_site()).code == 0
    good = path.read_text()
    path.write_text(good.replace("BACKEND_AUTH=kerberos", "BACKEND_AUTH="))
    assert problems_in(path) == ["BACKEND_AUTH must be kerberos or basic"]          # so the server says
    done = run(path, [])
    assert "This file already has settings the server can start with." not in done.text and "[1/8]" in done.text
    assert "BACKEND_AUTH must be kerberos or basic" in flow.problems_of({"BACKEND_AUTH": "", "IMPALA_HOSTS": "impala1"}, set(flow.MANAGED))
    assert flow.settings_of({"IMPALA_KRB_SERVICE": ""}, {"IMPALA_KRB_SERVICE"}).impala_krb_service == ""


def test_the_other_lines_of_the_file_are_in_place_while_the_cluster_is_asked(home, monkeypatch):
    """A KRB5_CONFIG or a proxy in the settings file reaches the server's process. The wizard's kinit gets them too."""
    monkeypatch.delenv("KRB5_CONFIG", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    path = home / "conf/mcp/cloudera-mcp.env"
    path.write_text(path.read_text() + "KRB5_CONFIG=/opt/site/krb5.conf\nNO_PROXY=.corp.test\n")
    before = dict(os.environ)
    done = run(path, a_site())
    assert done.code == 0 and (done.made.environment.get("KRB5_CONFIG"), done.made.environment.get("NO_PROXY")) == ("/opt/site/krb5.conf", ".corp.test")
    assert dict(os.environ) == before and "KRB5_CONFIG=/opt/site/krb5.conf" in path.read_text()


def test_root_goes_on_as_the_account_that_owns_the_settings_file(tmp_path, monkeypatch):
    """What the file names would otherwise be followed with root's rights: a policy file's code, a KRB5_CONFIG, a file to read and send."""
    path = tmp_path / "conf" / "mcp" / "cloudera-mcp.env"
    assert flow.owner_to_work_as(path, by_root=False) is None          # anybody else stays who they are
    mine = flow.owner_to_work_as(path, by_root=True)          # not there yet: the folder it will be made in says whose it is
    assert mine.st_uid == os.getuid() != 0
    assert Path("/").stat().st_uid == 0 and flow.owner_to_work_as(Path("/no-such-folder-of-cloudera-mcp/conf/mcp/x.env"), by_root=True) is None          # root's own: root goes on
    did = []
    import pwd
    account = pwd.getpwuid(os.getuid())
    monkeypatch.setenv("HOME", "/root")
    for name in ("initgroups", "setgroups", "setgid", "setuid"):
        monkeypatch.setattr(os, name, lambda *args, name=name: did.append((name, *args)))
    assert flow.work_as(mine) == account.pw_name
    assert did == [("initgroups", account.pw_name, account.pw_gid), ("setgid", account.pw_gid), ("setuid", os.getuid())]          # the groups first, the user last
    assert os.environ["HOME"] == account.pw_dir


def test_an_answer_is_read_for_the_kind_of_trouble_by_what_it_says_first():
    assert flow.reason("HTTP 401: Authentication refused") == "identity"          # not "refused": it was reached
    assert flow.reason("HTTP code 401: Unauthorized") == "identity"
    assert flow.reason("HTTP 404: no such page at http://ranger1:14010/service") == "absent"          # 401 inside another number
    assert flow.reason("HTTP 403: Connection refused by policy") == "other"
    assert flow.reason("could not reach ranger1:6080: [SSL: WRONG_VERSION_NUMBER] wrong version number (_ssl.c:1006)") == "reach"          # not a port that speaks TLS
    assert flow.reason("could not reach atlas1:31443: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate") == "certificate"
    assert flow.reason('Fail to fetch data from the url, err: "<urlopen error [Errno 61] Connection refused>"') == "reach"
    assert flow.reason("LDAP unavailable at ldaps://ipa1:636: socket ssl wrapping error: [SSL: CERTIFICATE_VERIFY_FAILED] self-signed certificate in certificate chain") == "certificate"


def test_a_refusal_in_words_of_its_own_still_stops_the_password_there(home):
    made = Made(password="right-one")
    made.refusal = "HTTP 401: Authentication refused"
    answers = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, "", "impala1.corp.test,impala2.corp.test,impala3.corp.test", "", "3",
               "", "ranger1.corp.test", "2", "", "atlas1.corp.test", "2", "", *SERVING, *FILES, *WRITE]
    done = run(home / "conf/mcp/cloudera-mcp.env", answers, made, secrets=["wrong-one"])
    assert done.code == 1 and not done.left and done.made.sent == ["wrong-one"], done.text


def test_a_file_that_takes_the_place_of_another_keeps_who_could_read_it(tmp_path):
    settings, password, new = tmp_path / "mcp.env", tmp_path / "backend-password", tmp_path / "new.env"
    for file, mode in ((settings, 0o644), (password, 0o644)):
        file.write_text("old\n")
        file.chmod(mode)
    flow.private(settings, "MCP_PORT=8770\n")
    flow.private(password, "s3cret\n", others=False)
    flow.private(new, "MCP_PORT=8770\n")
    modes = [stat.S_IMODE(file.stat().st_mode) for file in (settings, password, new)]
    assert modes == [0o644, 0o640, 0o600]          # as it was; a password never for everybody; a new file its owner's only
    assert settings.read_text() == "MCP_PORT=8770\n" and settings.stat().st_gid == tmp_path.stat().st_gid


def test_a_password_is_not_sent_over_http_without_a_word(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    services = ["", "impala1.corp.test", "", "", "http://ranger1.corp.test:6080", "", "ranger1.corp.test", "", "atlas1.corp.test", ""]          # Enter: no. Then https
    answers = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, *services, "kim", *SERVING, *FILES, *WRITE]
    done = run(path, answers, Made(password="right-one"), secrets=["right-one"])
    assert done.code == 0 and not done.left, done.text
    assert "Not an https address: http://ranger1.corp.test:6080" in done.text and settings_in(path).ranger_url == "https://ranger1.corp.test:6182"
    assert ("ranger", "") in done.made.asked and len(done.made.sent) == done.made.sent.count("right-one")


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_folder_that_cannot_be_written_is_said_before_the_questions(home):
    """As on a server where the settings file is the service account's and its folder is root's."""
    path = home / "conf/mcp/cloudera-mcp.env"
    before = path.read_text()
    path.parent.chmod(0o500)
    try:
        done = run(path, a_site())
        assert done.code == 2 and "cannot write to" in done.text and "[1/8]" not in done.text and len(done.left) == len(a_site())
        path.parent.chmod(0o700)
        assert run(path, a_site()).code == 0          # the folder given: a file the server starts with
        written = path.read_text()
        path.parent.chmod(0o500)
        done = run(path, ["kim"], Made(refuses={"atlas"}))          # no question about what to do: there is only the check
        assert done.code == 1 and not done.left and "so setup only runs the checks" in done.text and ("atlas", "kim") in done.made.asked
        assert "atlas.proxyuser.mcpclient.hosts=*" in done.text and "could not be saved" in done.text and path.read_text() == written
    finally:
        path.parent.chmod(0o700)
    assert before != written


# ── what a real cluster answered (a CDP 7.3.3 cluster with Kerberos, Auto-TLS and FreeIPA, 2026-12-31) ─────
SHORT_NAME = "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: Hostname mismatch, certificate is not valid for 'cdp1'. (_ssl.c:1006)"
NO_SUCH_SERVICE = "no Kerberos ticket for the service HTTP/cdp9.corp.test: Server HTTP/cdp9.corp.test@CORP.TEST not found in Kerberos database"


def test_the_words_of_a_real_cluster_are_read_for_what_they_mean():
    assert flow.reason(SHORT_NAME) == "name"          # the authority is trusted: it is the name that is not the certificate's
    assert flow.reason("could not reach cdp2:31443: " + SHORT_NAME) == "name"
    assert flow.reason(NO_SUCH_SERVICE) == "name"          # the server's own account is fine: there is no such service at that name
    assert flow.reason("(('Unspecified GSS failure. Minor code may provide more information', 851968), "
                       "('Server impala/cdp9.corp.test@CORP.TEST not found in Kerberos database', -1765328377))") == "name"
    assert flow.reason("kinit failed for mcpclient@CORP.TEST with /x/mcp.keytab: Client 'mcpclient@CORP.TEST' not found in Kerberos database") == "identity"
    assert flow.reason("HTTP 404:") == "absent"          # Atlas asked at Ranger's address
    assert flow.reason('Fail to fetch data from the url, err: "<urlopen error [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: '
                       'self signed certificate in certificate chain (_ssl.c:1006)>"') == "certificate"
    assert flow.reason('Fail to fetch data from the url, err: "<urlopen error [Errno -2] Name or service not known>"') == "reach"
    assert flow.reason("LDAP unavailable at ldaps://ipa1.corp.test:389: socket ssl wrapping error: [Errno 104] Connection reset by peer") == "reach"
    assert flow.reason("could not reach cdp3.corp.test:6080: Failed to establish a new connection: [Errno 111] Connection refused") == "reach"
    assert flow.reason("HTTP 401: Full authentication is required to access this resource") == "identity"          # Atlas, of a user it may not act for
    assert flow.reason("HTTP 403: User: mcpclient is not allowed to impersonate admin") == "other"


def test_a_host_name_that_is_not_the_services_own_is_said_as_that(home):
    """A short name and a name Kerberos has no service at: neither is the certificate bundle's or the keytab's fault."""
    made = Made()
    made.says = {"ranger": NO_SUCH_SERVICE, "atlas": "could not reach cdp2:31443: " + SHORT_NAME}
    services = ["", "impala1.corp.test", "", "", "cdp9.corp.test", "2", "", "cdp2", "2", ""]          # 2: keep the answer and go on
    done = run(home / "conf/mcp/cloudera-mcp.env", [*BACKEND, *TRUST, *CALLERS, *services, "kim", *SERVING, *FILES, *WRITE], made)
    assert done.code == 1 and not done.left, done.text
    assert done.said.count("the host name is not the one in the service's certificate") == 2
    assert "does not contain the CA" not in done.text and "the server's own account is not accepted" not in done.text
    sheet = (home / "conf/mcp/cluster-request.txt").read_text()
    assert sheet.count("The host name in the address does not match the service") == 2 and "could not sign in" not in sheet and "not trusted" not in sheet


def test_an_address_where_something_else_answers_is_said_as_that(home):
    made = Made()
    made.says = {"atlas": "HTTP 404:"}
    services = ["", "impala1.corp.test", "", "", "ranger1.corp.test", "", "ranger1.corp.test:6182", "2", ""]
    done = run(home / "conf/mcp/cloudera-mcp.env", [*BACKEND, *TRUST, *CALLERS, *services, "kim", *SERVING, *FILES, *WRITE], made)
    assert done.code == 1 and not done.left, done.text
    assert "something responds at this address, but it is not this service" in done.said
    assert "This service is not at that address" in (home / "conf/mcp/cluster-request.txt").read_text()


def test_a_name_that_is_not_the_certificates_does_not_stop_the_password_going_to_the_next_address(home):
    """The password did not leave: the connection was given up before it. A coordinator written by its short name is
    not a refusal of the account."""
    made = Made(password="right-one")
    made.says = {}
    real = made.services

    def services(settings, user=""):
        if settings.impala_hosts == ["cdp1"]:
            return [Finding(FAILED, "Impala cdp1:28000", SHORT_NAME)]
        return real(settings, user)
    made.services = services
    answers = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, "", "cdp1,impala2.corp.test", "", "2",          # 2: keep the answer and go on
               "", "ranger1.corp.test", "", "atlas1.corp.test", "", "kim", *SERVING, *FILES, *WRITE]
    done = run(home / "conf/mcp/cloudera-mcp.env", answers, made, secrets=["right-one"])
    assert not done.left and "the host name is not the one in the service's certificate" in done.said, done.text
    assert ("impala", "") in done.made.asked and ("ranger", "") in done.made.asked          # the second coordinator and the other services were asked
    assert done.made.sent and set(done.made.sent) == {"right-one"}


def test_what_was_asked_stays_in_its_column_for_long_names_and_korean(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    services = ["", "impala-coordinator-01.prod.corp.test,impala-coordinator-02.prod.corp.test", "", "", "ranger1.corp.test", "", "atlas1.corp.test", ""]
    done = run(path, [*BACKEND, *TRUST, *CALLERS, *services, "kim", *SERVING, *FILES, *WRITE], language="ko")
    assert done.code == 0 and not done.left, done.text
    check = done.text[done.text.index("설정 전체를 클러스터에 확인"):].splitlines()
    lines = [re.match(r"^  (?:ok|FAILED)\s+.*?\s{2,}(?=\S)", line) for line in check if line.startswith(("  ok ", "  FAILED"))]
    assert len(lines) == 11 and all(lines) and len({flow.wide(found[0]) for found in lines}) == 1          # what they found starts in one column
    assert "kim 대리로 응답" in done.text and "응답 (mcpclient 계정으로 실행)" in done.text
    assert "  ok      Knox 서명 키 " in done.text and "Knox signing keys" not in done.text          # what was asked, in the person's language too
    assert flow.wide("kim 대리") == 8 and flow.columns({"IMPALA_HOSTS": "a.test, b.test"}) == flow.WIDTH


# ── whether a person can follow it (2026-12-31): the two languages were read side by side on a real cluster ─────
def test_what_to_have_ready_is_said_before_the_first_question_and_not_for_a_check(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    done = run(path, a_site())
    assert done.code == 0 and done.text.index("Have ready") < done.text.index("[1/8]")
    for needed in ("keytab file", "the host names of those in use: Knox", "the user name of one person", "Enter - to leave a value empty", "Nothing is saved until step 8",
                   "run setup again"):
        assert needed in done.said, needed
    again = run(path, ["", "kim"])          # settings that are there, checked only
    assert again.code == 0 and "Have ready" not in again.text
    korean = run(path, ["2", *[""] * 40], language="ko")          # through the questions again
    assert "준비할 것" in korean.text and "값을 비우려면 - 를 넣습니다" in korean.text


def test_what_went_well_is_said_in_the_wizards_own_words_and_language(monkeypatch):
    """The sentences of `cloudera-mcp --check` are a developer's, and English. Every one it says when a question went
    well has a sentence of the wizard's: asked here of the real check, so that a change of its words shows."""
    from cloudera_mcp import diagnose
    from cloudera_mcp.wizard.texts import Words
    settings = SimpleNamespace(impersonate=True, ldap_url="ldaps://ipa1.corp.test:636", oauth_issuer="https://login.corp.test/realms/corp",
                               impala_hosts=["impala1.corp.test"], impala_port=28000, ranger_url="https://ranger1.corp.test:6182",
                               atlas_url="https://atlas1.corp.test:31443", semantic_search=True, http_timeout_seconds=5, ca_bundle="",
                               semantic_search_url="https://knox1.corp.test:8443/gateway/cdp-proxy-api/opensearch", semantic_search_token_url="")
    kerberos = SimpleNamespace(ensure=lambda force=False: None, principal="mcpclient@CORP.TEST", keytab="/x/mcp.keytab")
    callers = SimpleNamespace(knox=SimpleNamespace(warm=lambda: ["3f8a"]), ldap=SimpleNamespace(reach=lambda: None),
                              oauth=SimpleNamespace(warm=lambda: ["key-1", "key-2"]))
    impala = SimpleNamespace(probe=lambda host, user: (user or "mcpclient@CORP.TEST", "impalad version 4.5.0.7.3.3.0-56 RELEASE"))
    http = SimpleNamespace(probe=lambda url, path, user: {"loginId": user or "mcpclient", "userName": user or "mcpclient", "Version": "2.4.0"})
    monkeypatch.setattr(diagnose.requests, "get", lambda *args, **how: SimpleNamespace(status_code=401))
    said = {}
    for user in ("", "kim"):
        for finding in diagnose.run(settings, kerberos, callers, impala, http, user):
            if finding.state == OK:
                for language in ("en", "ko"):
                    sentence = flow.Wizard.said(SimpleNamespace(words=Words(language)), finding)
                    assert sentence != finding.detail, finding
                    said[finding.what, user, language] = sentence
    assert len(said) == 32          # 8 things asked as the server itself and again for a user, in two languages
    assert said["Kerberos", "", "ko"] == "mcpclient@CORP.TEST의 티켓을 받았습니다" and said["Knox signing keys", "", "en"] == "signing keys received: 1"
    assert set(flow.LABELS) <= {what for what, _, _ in said}          # what is given another name is what the check calls it
    assert said["Sign-in server keys", "", "ko"] == "https://login.corp.test/realms/corp: 서명 키 2개를 받았습니다"
    assert said["LDAP", "", "en"] == "ldaps://ipa1.corp.test:636 responds"
    assert said["Impala impala1.corp.test:28000", "", "ko"] == "응답 (mcpclient@CORP.TEST 계정으로 실행)"          # the version is left out
    assert said["Atlas atlas1.corp.test:31443", "kim", "ko"] == "kim 대리로 응답" and said["Ranger ranger1.corp.test:6182", "kim", "en"] == "responds on behalf of kim"
    assert said["Semantic Search knox1.corp.test:8443", "", "en"] == "responds through cdp-proxy-api (asks for sign-in, as expected)"          # not "asks for a credential"
    refused = Finding(FAILED, "Ranger ranger1.corp.test:6182", "HTTP 403: User: mcpclient is not allowed to impersonate admin")
    assert flow.Wizard.said(SimpleNamespace(words=Words("ko")), refused) == refused.detail          # a refusal stays in the service's words


@pytest.mark.parametrize("language", ["en", "ko"])
def test_what_the_wizard_says_stays_within_a_hundred_columns(home, language):
    """On a terminal of the usual width a longer line is broken wherever the terminal likes, and the columns are lost."""
    made = Made(refuses={"atlas"})
    made.says = {"ranger": "could not reach ranger1.corp.test:6182: " + SHORT_NAME}
    services = ["", "impala1.corp.test,impala2.corp.test", "", "", "ranger1.corp.test", "2", "", "atlas1.corp.test", "y", "", ""]
    done = run(home / "conf/mcp/cloudera-mcp.env", [*BACKEND, *TRUST, *CALLERS, *services, "kim", *SERVING, *FILES, *WRITE], made, language=language)
    assert done.code == 1 and not done.left, done.text
    own = [line for line in done.text.splitlines() if str(home) not in line and "://" not in line]          # a path or an address is as long as it is
    assert len(own) > 90 and not [line for line in own if flow.wide(line) > 100], [line for line in own if flow.wide(line) > 100]
    folded = done.text[done.text.index("  FAILED  Ranger ranger1.corp.test:6182\n"):]
    assert folded.splitlines()[1].startswith(" " * 10 + "could not reach") and "certificate is not valid for 'cdp1'. (_ssl.c:1006)" in " ".join(folded.split())
    acting = "for kim: " if language == "en" else "kim 대리: "
    assert f"  {acting}atlas does not let 'mcpclient' act for 'kim'" in done.text          # a refusal for a user is marked as that


def test_a_long_sentence_is_folded_under_its_own_start_and_a_path_stays_with_its_words():
    from cloudera_mcp.wizard.texts import Words, fold
    text = "  " + "word " * 30 + "end\n    - " + "item " * 30 + "end\nshort"
    lines = fold(text).splitlines()
    assert all(len(line) <= 100 for line in lines) and lines[-1] == "short" and " ".join(text.split()) == " ".join(" ".join(lines).split())
    assert lines[1].startswith("  word") and [line[:6] for line in lines if "item" in line][1] == "      "          # under the item's words, not its dash
    assert fold("  " + "x" * 150) == "  " + "x" * 150          # a word is never broken
    two = fold("  " + "word " * 21 + "end").splitlines()          # 110 columns: not 100 and a last line of two words
    assert len(two) == 2 and abs(len(two[0]) - len(two[1])) < 12, two
    long_path = "/opt/" + "very-long-folder-name/" * 6 + "cloudera-mcp.env"
    assert Words("en").lines("write.done", path=long_path) == f"  Written: {long_path}"          # folded before the path is filled in
    assert Words("ko").lines("root.own_file").count("\n") == 1          # a paragraph of the wizard's own is folded for it


def test_which_topology_to_choose_is_said_when_knox_has_more_than_one(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    made = Made()
    made.topologies = {"homepage": frozenset({"3f8a"}), "kt-kerberos": frozenset({"3f8a"})}
    done = run(path, a_site(), made)
    assert done.code == 0 and "homepage, kt-kerberos" in done.text and "They use the same signing key, so any of them works." in done.text
    made = Made()
    made.topologies = {"homepage": frozenset({"3f8a"}), "kt-kerberos": frozenset({"77c1"})}
    done = run(path, ["2", *[""] * 40], made)
    assert "Their signing keys differ: choose the one users get their tokens from." in done.text
    made = Made()
    made.topologies = {}
    done = run(home / "conf/mcp/cloudera-mcp.env", ["2", *[""] * 40], made, language="ko")
    assert "Knox에 흔한 토폴로지 이름(homepage, kt-kerberos, cdp-proxy-token)으로는 서명 키가 없습니다." in done.text
    assert "어느 것을 골라도" not in run(path, ["2", *[""] * 40]).text          # one topology: there is nothing to choose


def test_a_new_site_is_shown_its_settings_without_marks_and_a_site_in_use_what_changes(home):
    """Against the example every value is "changed", which reads as if the person had settings before."""
    path = home / "conf/mcp/cloudera-mcp.env"
    done = run(path, a_site())
    assert done.code == 0 and "Settings to write:" in done.text
    assert not [mark for mark in ("(changed)", "(new)", "(switched off)") if mark in done.text]
    again = [*BACKEND, *TRUST, "1", "", "", "n", "", "ranger1.corp.test", "", "atlas1.corp.test", "", "kim", "8771", "", *WRITE]          # Knox only; no Impala; another port
    done = run(path, ["2", *again])
    assert done.code == 0 and not done.left, done.text
    assert "Settings to write (unmarked lines are unchanged):" in done.text
    assert "  MCP_PORT=8771   (changed)" in done.text and "  # LDAP_URL   (switched off)" in done.text and "  # IMPALA_HOSTS   (switched off)" in done.text
    assert "  RANGER_URL=https://ranger1.corp.test:6182\n" in done.text          # as it was: no mark


@pytest.mark.skipif(os.geteuid() == 0, reason="root enters every folder")
def test_a_file_in_a_folder_the_account_may_not_enter_is_a_file_it_cannot_read(home, monkeypatch):
    """As the server's account on a machine where the example's keytab path is another installation's secrets/, kept
    for root. Looking at such a path is an error to pathlib; to the wizard it is a file to ask for."""
    closed = home / "closed"
    closed.mkdir()
    (closed / "mcp.keytab").write_bytes(b"keys")
    (closed / "ca.pem").write_text((home / "conf/ca-bundle.pem").read_text())
    path = home / "conf/mcp/cloudera-mcp.env"
    text = path.read_text().replace("<", "").replace(">", "")          # no placeholders left: the values are a site's own
    lines = [f"KRB_KEYTAB={closed}/mcp.keytab" if line.startswith("KRB_KEYTAB=") else f"CA_BUNDLE={closed}/ca.pem" if line.startswith("CA_BUNDLE=") else line
             for line in text.splitlines()]
    path.write_text("\n".join(lines) + "\n")
    assert f"KRB_KEYTAB={closed}/mcp.keytab" in path.read_text() and f"CA_BUNDLE={closed}/ca.pem" in path.read_text()
    closed.chmod(0o000)
    try:
        assert not flow.readable(closed / "mcp.keytab") and not flow.there(closed / "mcp.keytab") and flow.there(home)
        assert flow.problems_of({"BACKEND_AUTH": "kerberos", "KRB_KEYTAB": f"{closed}/mcp.keytab", "KRB_PRINCIPAL": "mcpclient@CORP.TEST",
                                 "CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa1.corp.test", "LDAP_USER_DN_PATTERN": "uid={user},dc=corp,dc=test",
                                 "IMPALA_HOSTS": "impala1.corp.test"}, set(flow.MANAGED)) == [
            f"KRB_KEYTAB: this account cannot look at it (Permission denied): {closed}/mcp.keytab"]          # the server says so too, and does not fall over
        # each is said and stays the answer offered: Enter asks again, and the path of another file is typed
        answers = ["", "", str(home / "secrets/mcpclient.keytab"), "", str(home / "conf/ca-bundle.pem"), *CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE]
        done = run(path, answers)
        assert done.code == 0 and not done.left, done.text
        for named in (f"{closed}/mcp.keytab", f"{closed}/ca.pem"):
            assert f"The file the settings name is gone, or this account cannot read it: {named}" in done.text
            assert f"No such file, or it cannot be read: {named}" in done.text
        settings = settings_in(path)
        assert (settings.krb_keytab, settings.ca_bundle) == (str(home / "secrets/mcpclient.keytab"), str(home / "conf/ca-bundle.pem"))
    finally:
        closed.chmod(0o700)


# ── what an independent review of that found (2026-12-31) ────────────────────────────────────
def test_a_file_filled_in_by_hand_with_one_placeholder_left_is_a_site_in_use(home):
    """It was treated as a new site, and settings that were in use were switched off without a line saying so."""
    path = home / "conf/mcp/cloudera-mcp.env"
    assert run(path, a_site()).code == 0          # a site in use
    path.write_text(path.read_text().replace("ATLAS_URL=https://atlas1.corp.test:31443", "ATLAS_URL=https://<atlas-host>:31443"))
    assert "ATLAS_URL=https://<atlas-host>:31443" in path.read_text()
    again = ["2", *BACKEND, *TRUST, "1", "", "", "", "", "", "n", "y", "atlas1.corp.test", "", "kim", "8771", "", *WRITE]          # Knox only; no Ranger
    done = run(path, again)
    assert done.code == 0 and not done.left, done.text
    assert "Settings to write (unmarked lines are unchanged):" in done.text and "  MCP_PORT=8771   (changed)" in done.text
    assert "  # LDAP_URL   (switched off)" in done.text and "  # RANGER_URL   (switched off)" in done.text
    assert "  ATLAS_URL=https://atlas1.corp.test:31443   (changed)" in done.text
    assert settings_in(path).atlas_url == "https://atlas1.corp.test:31443" and settings_in(path).ranger_url == ""


def test_a_site_that_uses_the_systems_certificates_is_offered_them_again(home):
    """"Run setup again: the settings written are then the defaults" has to hold for an answer of nothing too."""
    path = home / "conf/mcp/cloudera-mcp.env"
    done = run(path, [*BACKEND, "-", *CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and "CA_BUNDLE" not in envfile.values(path.read_text())
    again = run(path, ["2", *BACKEND, "", *CALLERS[:1], "", "", "", "", "", "", *[""] * 8, "kim", *SERVING, *FILES, *WRITE])
    assert again.code == 0 and "CA bundle file (PEM): " in again.text and "CA bundle file (PEM) [" not in again.text
    assert "CA_BUNDLE" not in envfile.values(path.read_text())          # Enter did not bring in the file found on the server


def test_knoxs_keys_are_the_same_only_when_everything_about_them_is(monkeypatch, home):
    bodies = {}

    def get(address, **how):
        name = address.split("/gateway/")[1].split("/")[0]
        if bodies.get(name) is None:
            return SimpleNamespace(status_code=404, text="")
        return SimpleNamespace(status_code=200, text=bodies[name])
    monkeypatch.setattr(cluster_module.requests, "get", get)
    ask = lambda: cluster_module.Cluster().knox_topologies("knox1.corp.test:8443", "")
    bodies.update(homepage='{"keys": [{"kid": "a", "n": "one"}]}', **{"kt-kerberos": '{"keys": [{"n": "one", "kid": "a"}]}'})
    found = ask()
    assert list(found) == ["homepage", "kt-kerberos"] and found["homepage"] == found["kt-kerberos"] != frozenset()          # the order within a key says nothing
    bodies["kt-kerberos"] = '{"keys": [{"kid": "a", "n": "another"}]}'          # the same id over another key
    found = ask()
    assert found["homepage"] != found["kt-kerberos"]
    bodies.update(homepage='{"keys": [{"kty": "EC", "x": "1"}]}', **{"kt-kerberos": '{"keys": [{"kty": "EC", "x": "2"}]}'})          # no id, no modulus
    found = ask()
    assert found["homepage"] != found["kt-kerberos"]
    for odd in ('{"keys": 5}', '{"keys": true}', '{"keys": null}', '["keys"]', '{"keys": "x"}', 'not json "keys"'):          # nothing is raised
        bodies.update(homepage=odd, **{"kt-kerberos": odd})
        assert ask() == {"homepage": frozenset(), "kt-kerberos": frozenset()}, odd
    # keys that could not be read are neither the same nor different, and an address that did not answer says nothing of the names
    path = home / "conf/mcp/cloudera-mcp.env"
    made = Made()
    made.topologies = {"homepage": frozenset(), "kt-kerberos": frozenset()}
    done = run(path, a_site(), made)
    assert done.code == 0 and "homepage, kt-kerberos" in done.text and "same signing key" not in done.text and "keys differ" not in done.text
    made = Made()
    made.topologies = None
    done = run(path, ["2", *[""] * 40], made)
    assert "Knox topologies with a signing key" not in done.text and "usual topology names" not in done.text


def test_a_long_answer_in_korean_is_folded_by_the_columns_it_takes(home):
    made = Made()
    made.says = {"ranger": "서비스가 요청을 거절했습니다 " * 12}          # a service or a system that answers in Korean
    services = ["", "impala1.corp.test,impala2.corp.test", "", "", "ranger1.corp.test", "2", "", "atlas1.corp.test", "", ""]
    done = run(home / "conf/mcp/cloudera-mcp.env", [*BACKEND, *TRUST, *CALLERS, *services, "kim", *SERVING, *FILES, *WRITE], made, language="ko")
    assert not done.left and "서비스가 요청을 거절했습니다" in done.text
    assert not [line for line in done.text.splitlines() if "거절했습니다" in line and flow.wide(line) > 100]


def test_a_sentence_that_quotes_a_service_is_folded_with_its_words_in_it():
    from cloudera_mcp.wizard.texts import Words
    long = "the directory said something that goes on and on " * 5
    for key, fill in (("ldap.try_refused", {}), ("trust.unreadable", {}), ("serving.pair", {}), ("check.sheet_unsaved", {"path": "/x/cluster-request.txt"}),
                      ("file.unreadable_value", {"path": "/x/cloudera-mcp.env"})):
        for language in LANGUAGES:
            shown = Words(language).lines(key, detail=long.strip(), **fill)
            assert max(flow.wide(line) for line in shown.splitlines()) <= 100, (key, language, shown)
            assert " ".join(shown.split()) == " ".join(Words(language)(key, detail=long.strip(), **fill).split())          # nothing lost


def test_the_lines_are_as_wide_as_a_narrower_terminal():
    """On a terminal of 80 columns a line of 81 to 100 is broken by the terminal, anywhere, and the columns are lost."""
    from cloudera_mcp.wizard.texts import Words
    assert (Words("en").width, Words("en", 80).width, Words("en", 500).width, Words("en", 20).width, Words("en", 0).width) == (100, 80, 100, 60, 60)
    for language in LANGUAGES:
        for key in TEXTS:
            if key.startswith(("request.", "sheet.")) or "{path}" in TEXTS[key][language] or "{doc}" in TEXTS[key][language]:
                continue          # a path or an address is as long as it is
            shown = Words(language, 80).lines(key, **{name: "x" for name in fields_of(TEXTS[key][language])})
            words = [word for line in shown.splitlines() for word in line.split()]
            assert max(flow.wide(line) for line in shown.splitlines()) <= max(80, *(flow.wide(word) + 6 for word in words)), (key, language, shown)
    # the wizard itself, on such a terminal: what a check found goes under what was asked
    shown = []
    wizard = SimpleNamespace(words=Words("en", 80), width=flow.WIDTH, t=SimpleNamespace(write=shown.append))
    wizard.named, wizard.said = (lambda what: what), (lambda finding: finding.detail)
    flow.Wizard.show(wizard, [Finding(OK, "Impala impala1.corp.test:28000", "responds (runs as mcpclient@CORP.TEST)"), Finding(OK, "LDAP", "it responds")])
    assert shown == ["  ok      Impala impala1.corp.test:28000", "          responds (runs as mcpclient@CORP.TEST)",
                     "  ok      LDAP                                      it responds"]


# ── what the review before publishing found (2026-12-31) ─────────────────────────────────────
@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_a_file_the_site_names_and_cannot_be_read_is_not_switched_off_by_enter(home):
    """It was dropped from what is offered without a word: Enter then meant no TLS, or the system's certificates."""
    path = home / "conf/mcp/cloudera-mcp.env"
    certificate, key = a_certificate(home / "secrets", "mcp")
    assert run(path, [*BACKEND, *TRUST, *CALLERS, *SERVICES, "kim", "", "y", certificate, key, *FILES, *WRITE]).code == 0          # a site in use, with TLS
    before = path.read_text()
    again = ["2", *BACKEND, *TRUST, *CALLERS[:1], "", "", "", "", "", "", *[""] * 8, "kim", "", ""]          # as it is, up to the certificate
    Path(certificate).chmod(0o000)
    try:
        done = run(path, [*again, "", ""])          # Enter, and Enter once more: asked again each time, and then the terminal closes
        assert done.code == 130 and path.read_text() == before
        assert f"The file the settings name is gone, or this account cannot read it: {certificate}" in done.text
        assert done.text.count(f"No such file, or it cannot be read: {certificate}") == 2 and "No TLS" not in done.text
        done = run(path, [*again, "-", *WRITE])          # switched off by saying so
        assert done.code == 0 and not done.left and "  # MCP_TLS_CERT   (switched off)" in done.text and settings_in(path).tls_cert == ""
    finally:
        Path(certificate).chmod(0o600)


def test_a_bundle_the_site_names_and_is_gone_is_said_and_stays_the_answer_offered(home, tmp_path_factory):
    path = home / "conf/mcp/cloudera-mcp.env"
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "site-ca.pem"
    elsewhere.write_text((home / "conf/ca-bundle.pem").read_text())
    assert run(path, [*BACKEND, str(elsewhere), *CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE]).code == 0
    assert settings_in(path).ca_bundle == str(elsewhere)
    elsewhere.unlink()
    before = path.read_text()
    done = run(path, [*BACKEND, "", ""])          # a server would not start: no "check only" to choose. Enter, and Enter again
    assert done.code == 130 and path.read_text() == before
    assert f"The file the settings name is gone, or this account cannot read it: {elsewhere}" in done.text
    assert done.text.count(f"No such file, or it cannot be read: {elsewhere}") == 2          # asked again: neither the bundle in conf/ nor the system's
    assert "system's certificates will be used" not in done.text and f"[{home / 'conf/ca-bundle.pem'}]" not in done.text
    rest = [*CALLERS[:1], "", "", "", "", "", "", *[""] * 8, "kim", *SERVING, *WRITE]
    done = run(path, [*BACKEND, str(home / "conf/ca-bundle.pem"), *rest])          # another bundle, by its path
    assert done.code == 0 and not done.left, done.text
    assert settings_in(path).ca_bundle == str(home / "conf/ca-bundle.pem") and f"  CA_BUNDLE={home / 'conf/ca-bundle.pem'}   (changed)" in done.text
    # a line with nothing after the = is not a bundle the site named: the system's certificates are what it uses
    path.write_text(path.read_text().replace(f"CA_BUNDLE={home / 'conf/ca-bundle.pem'}", "CA_BUNDLE="))
    done = run(path, ["2", *BACKEND, ""])
    assert "CA bundle file (PEM): " in done.text and "CA bundle file (PEM) [" not in done.text and "system's certificates will be used" in done.text


def test_the_paths_the_example_names_are_known_as_the_examples(home):
    """Only those are passed by without a word when they are not there, and only in a file that is still the example."""
    assert {name: flow.envfile.values(EXAMPLE.read_text())[name] for name in flow.EXAMPLE_PATHS} == flow.EXAMPLE_PATHS
    path = home / "conf/mcp/cloudera-mcp.env"
    done = run(path, a_site())          # the example, on a machine without /opt/cloudera-mcp-chat: the files of this folder are offered
    assert done.code == 0 and "The file the settings name is gone" not in done.text


def test_the_request_sheet_is_a_document_whatever_the_terminal_is_as_wide_as():
    """Folded to a terminal of 80 columns, the line to copy into Cloudera Manager was broken in two."""
    from cloudera_mcp.wizard.texts import Words
    for language in LANGUAGES:
        wizard = SimpleNamespace(words=Words(language, 60), check_user="kim", path=Path("/opt/x/conf/mcp/cloudera-mcp.env"))
        requests = [flow.Request(f"delegation.{service}", f"{service} (kim)", "HTTP 403: " + "not allowed to impersonate " * 8) for service in ("impala", "ranger", "atlas")]
        sheet = flow.Wizard.sheet(wizard, requests, "mcpclient/host1.corp.test@CORP.TEST", "2026-12-31 09:00")
        for whole in ("         mcpclient=<", "         ranger.proxyuser.mcpclient.hosts=*\n", "         ranger.proxyuser.mcpclient.groups=<", "         atlas.proxyuser.mcpclient.groups=<"):
            line = next(line for line in sheet.splitlines() if line.startswith(whole.rstrip("\n")))
            assert line.endswith(">") or line.endswith("=*"), line          # from the name to the end of what to put in
        assert max(flow.wide(line) for line in sheet.splitlines() if "/opt/x/" not in line) <= 100


def test_a_password_file_that_cannot_be_read_stops_the_server_with_a_sentence(home, monkeypatch):
    """`Settings()` read the file as it was made, before any check: a traceback for a file that is gone."""
    known = set(flow.MANAGED)
    basic = {"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa1.corp.test", "LDAP_USER_DN_PATTERN": "uid={user},dc=corp,dc=test", "IMPALA_HOSTS": "impala1.corp.test",
             "BACKEND_AUTH": "basic", "BACKEND_USER": "svc_mcp", "BACKEND_PASSWORD_FILE": str(home / "secrets/gone")}
    gone = f"BACKEND_PASSWORD_FILE not found: {home / 'secrets/gone'}"
    assert flow.problems_of(basic, known) == [gone]
    kerberos = {**basic, "BACKEND_AUTH": "kerberos", "KRB_KEYTAB": str(home / "secrets/mcpclient.keytab"), "KRB_PRINCIPAL": "mcpclient@CORP.TEST"}
    assert flow.problems_of(kerberos, known) == [gone]          # a line left over stops it too, as it did
    assert flow.problems_of({**basic, "BACKEND_USER": ""}, known) == [gone, "BACKEND_AUTH=basic needs BACKEND_USER and BACKEND_PASSWORD (or BACKEND_PASSWORD_FILE)"]
    (home / "secrets/binary").write_bytes(b"\xff\xfe\x00")
    assert flow.problems_of({**basic, "BACKEND_PASSWORD_FILE": str(home / "secrets/binary")}, known) == [f"BACKEND_PASSWORD_FILE: it is not a text file: {home / 'secrets/binary'}"]
    with pytest.raises(ValueError, match="BACKEND_PASSWORD_FILE not found"):          # and the wizard puts no question to the cluster with what is left
        flow.settings_of(basic, known)
    # read once, when the settings are made: it may be a pipe that gives the password one time
    there, reads, read_text = str(home / "secrets/there"), [], Path.read_text
    Path(there).write_text("s3cret\n")
    with monkeypatch.context() as patched:          # undone here, and nothing else with it
        patched.setattr(Path, "read_text", lambda self, *more, **named: (reads.append(str(self)), read_text(self, *more, **named))[1])
        assert flow.problems_of({**basic, "BACKEND_PASSWORD_FILE": there}, known) == [] and reads.count(there) == 1
    env, before = home / "server.env", dict(os.environ)
    env.write_text("".join(f"{name}={value}\n" for name, value in basic.items()))
    for name in basic:          # what the shell exports does not stand in for the file's
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(server_module.diagnose, "run", lambda *more, **named: pytest.fail("the cluster was asked"))
    try:
        assert server_module.main(["--env-file", str(env), "--check"]) == 2          # the server itself: no traceback
    finally:          # what the server read from the file does not stay for the tests after this one
        os.environ.clear()
        os.environ.update(before)


def test_a_password_file_that_holds_no_password_is_not_kept(home):
    """A file that is not text read as an empty password, and that was sent."""
    path = home / "conf/mcp/cloudera-mcp.env"
    site = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE]
    assert run(path, site, Made(password="s3cret"), secrets=["s3cret"]).code == 0
    kept = home / "secrets/backend-password"
    assert flow.holds_password(str(kept)) and not flow.holds_password("") and not flow.holds_password(str(home))
    for content in (b"\xff\xfe\x00", b"\n"):
        kept.write_bytes(content)
        assert not flow.holds_password(str(kept))
        done = run(path, ["", ""], Made(password="s3cret"), secrets=["s3cret"])          # stops after the password is typed
        assert done.code == 130 and "Keep the existing password file" not in done.text
        assert f"The password file holds no password (it is empty, or not text): {kept}" in done.text and "The file the settings name is gone" not in done.text
    kept.unlink()
    done = run(path, ["", ""], Made(password="s3cret"), secrets=["s3cret"])
    assert done.code == 130 and f"The file the settings name is gone, or this account cannot read it: {kept}" in done.text


def test_a_refusal_after_another_service_took_the_password_is_about_that_service(home):
    """It was said of the password ("will not be sent again") and then sent again: a password one service took is
    right, and what the other refuses is the account."""
    path = home / "conf/mcp/cloudera-mcp.env"
    made = Made(password="right-one")
    made.says = {"ranger": "HTTP 401: Unauthorized"}
    services = ["", "impala1.corp.test,impala2.corp.test", "", "", "ranger1.corp.test", "2", "", "atlas1.corp.test", ""]          # 2: keep Ranger's answer
    done = run(path, ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, *services, "kim", *SERVING, *FILES, *WRITE], made, secrets=["right-one"])
    assert done.code == 1 and not done.left, done.text
    assert "This password will not be sent again." not in done.text and "Enter the service account's password again" not in done.text
    assert "Another service took the same password, so the password is not the cause." in done.said
    sheet = (home / "conf/mcp/cluster-request.txt").read_text()
    assert "A service did not accept the service account's sign-in" in sheet and "Another service accepted the same password." in " ".join(sheet.split())
    assert "did not send the password again" not in " ".join(sheet.split()) and "Checked: Ranger ranger1.corp.test:6182" in sheet


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_folder_the_wizard_cannot_write_to_is_said_when_it_is_known(home):
    """log/ and run/ were tried only after the last question."""
    path = home / "conf/mcp/cloudera-mcp.env"
    before = path.read_text()
    home.chmod(0o500)          # conf/ and secrets/ are there already; log/ and run/ cannot be made
    try:
        done = run(path, [*BACKEND, *TRUST, *CALLERS, *SERVICES, "kim", *SERVING, *FILES, "n"])
    finally:
        home.chmod(0o700)
    assert done.code == 2 and f"This account cannot write here: {home}\n  This file goes there: {home / 'log/mcp-audit.jsonl'}" in done.text
    assert "[8/8]" not in done.text and path.read_text() == before and not (home / "log").exists()
    # the path of the settings file itself: a folder, and a folder that is a link to nowhere
    done = run(home / "conf/mcp", [])
    assert done.code == 2 and "This path is a folder, not a file" in done.text
    (home / "dangling").symlink_to(home / "nowhere")
    done = run(home / "dangling/cloudera-mcp.env", [])
    assert done.code == 2 and f"cannot write to {home / 'dangling'}" in done.text
    assert flow.in_the_way(home / "new/deeper/file") is None and flow.in_the_way(path / "under-a-file") == path
    # a folder that is there is taken as it is: the wizard makes log/ and run/ only when they are missing, and writes
    # nothing in them. Whether the server can write there the server says itself, when it starts and in --check.
    (home / "log").mkdir()
    (home / "log").chmod(0o500)
    try:
        assert flow.in_the_way(home / "log", folder=True) is None and flow.in_the_way(home / "log/mcp-audit.jsonl") == home / "log"
        done = run(path, a_site())
    finally:
        (home / "log").chmod(0o700)
    assert done.code == 0 and not done.left and "cannot write here" not in done.text
    assert flow.in_the_way(path, folder=True) == path          # a file where the folder belongs
    assert flow.in_the_way(Path("/dev"), folder=True) is None          # AUDIT_LOG=/dev/stderr: nothing to make
    # the folder of the ticket file as well: log/ is there, run/ cannot be made
    shutil.rmtree(home / "run")
    shutil.copy(EXAMPLE, path)
    home.chmod(0o500)
    try:
        done = run(path, [*BACKEND, *TRUST, *CALLERS, *SERVICES, "kim", *SERVING, *FILES, "n"])
    finally:
        home.chmod(0o700)
    assert done.code == 2 and f"This file goes there: {home / 'run/krb5cc_mcp'}" in done.text and "mcp-audit.jsonl\n" not in done.text.split("[7/8]")[1]


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_place_the_file_names_already_is_looked_at_before_the_first_question(home, tmp_path_factory):
    """Without the standard layout the audit log's place is in the file from the start: it was found at step 7, after
    the password had been typed and sent."""
    closed = home / "closed"
    closed.mkdir()
    path = tmp_path_factory.mktemp("elsewhere") / "cloudera-mcp.env"          # no home folder around it
    path.write_text(EXAMPLE.read_text().replace("# AUDIT_LOG=/opt/cloudera-mcp-chat/log/mcp-audit.jsonl", f"AUDIT_LOG={closed}/var/mcp-audit.jsonl"))
    assert f"AUDIT_LOG={closed}/var/mcp-audit.jsonl" in path.read_text()
    closed.chmod(0o500)
    try:
        done = run(path, ["n"])
    finally:
        closed.chmod(0o700)
    assert done.code == 2 and f"This account cannot write here: {closed}" in done.text and "[1/8]" not in done.text


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_a_certificate_or_key_the_file_names_stays_the_answer_offered_on_a_new_site_too(home):
    """The example has the TLS lines switched off: one that is switched on is the site's, though nothing else is yet."""
    path = home / "conf/mcp/cloudera-mcp.env"
    certificate, key = a_certificate(home / "secrets", "mcp")
    text = path.read_text().replace("# MCP_TLS_CERT=/opt/cloudera-mcp-chat/secrets/server.crt", f"MCP_TLS_CERT={certificate}")
    path.write_text(text.replace("# MCP_TLS_KEY=/opt/cloudera-mcp-chat/secrets/server.key", f"MCP_TLS_KEY={key}"))
    assert settings_in(path).tls_cert == certificate and settings_in(path).tls_key == key
    upto = [*BACKEND, *TRUST, *CALLERS, *SERVICES, "kim", "", "y"]          # the port; clients on other machines
    Path(certificate).chmod(0o000)
    try:
        done = run(path, [*upto, "", ""])
    finally:
        Path(certificate).chmod(0o600)
    assert done.code == 130 and f"The file the settings name is gone, or this account cannot read it: {certificate}" in done.text
    assert done.text.count(f"No such file, or it cannot be read: {certificate}") == 2 and "No TLS" not in done.text
    # a key that is gone: - at the key goes back to the certificate, and - there serves without TLS. There was no way out but Ctrl-C
    Path(key).chmod(0o000)
    try:
        done = run(path, [*upto, "", "", "-", "-", *FILES, *WRITE])          # the certificate; Enter at the key asks again; -; -
    finally:
        Path(key).chmod(0o600)
    assert done.code == 0 and not done.left, done.text
    assert "A certificate is used with its key." in done.said and settings_in(path).tls_cert == "" and settings_in(path).tls_key == ""
    # Enter at the key with nothing to offer: the certificate that was typed is not thrown away
    shutil.copy(EXAMPLE, path)
    done = run(path, [*upto, certificate, "", "", key, *FILES, *WRITE])          # typed; Enter at the key; Enter takes the certificate again; the key
    assert done.code == 0 and not done.left, done.text
    assert f"[{certificate}]: " in done.text and (settings_in(path).tls_cert, settings_in(path).tls_key) == (certificate, key)


def test_a_long_answer_from_the_cluster_keeps_its_end():
    def ask():
        raise RuntimeError("HTTPSConnectionPool(host='atlas1.corp.test', port=31443): " + "x" * 400 + " [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")
    (finding,) = cluster_module._asked("Atlas atlas1.corp.test:31443", ask)
    assert finding.state == FAILED and len(finding.detail) <= 300 and flow.reason(finding.detail) == "certificate"


def test_three_more_sentences_are_read_for_what_they_are():
    assert flow.reason("could not read Knox's keys: HTTP Error 404: Not Found") == "absent"          # PyJWT's words for a wrong topology
    assert flow.reason("kinit failed for mcpclient@CORP.TEST with /x/mcp.keytab: kinit: Server not found in Kerberos database while getting initial credentials") == "identity"
    assert flow.reason("no Kerberos ticket for the service HTTP/atlas1: Server krbtgt/OTHER.TEST@CORP.TEST not found in Kerberos database") != "name"
    assert flow.reason("no Kerberos ticket for the service HTTP/atlas1: Server HTTP/atlas1@CORP.TEST not found in Kerberos database") == "name"
    from cloudera_mcp import diagnose
    long = diagnose._short(RuntimeError("HTTPSConnectionPool(host='login.corp.test', port=443): Max retries exceeded with url: /realms/" + "x" * 300
                                        + " (Caused by SSLError(SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed')))"))
    assert len(long) <= 300 and long.startswith("HTTPSConnectionPool(host='login.corp.test'") and flow.reason(long) == "certificate"
    assert diagnose._short(RuntimeError("short  and\nplain")) == "short and plain"


def test_a_file_with_nothing_but_empty_values_is_not_a_site_in_use(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    path.write_text("IMPALA_HOSTS=\nRANGER_URL=\nMCP_PORT=8770\n")
    done = run(path, [*BACKEND, *TRUST, *CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and not done.left and "Settings to write:" in done.text and "(changed)" not in done.text


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_an_earlier_request_that_cannot_be_replaced_is_said_to_be_out_of_date(home):
    path = home / "conf/mcp/cloudera-mcp.env"
    assert run(path, a_site()).code == 0
    sheet = path.with_name("cluster-request.txt")
    sheet.write_text("1. Impala does not allow the server to impersonate users\n")
    path.parent.chmod(0o500)
    try:
        done = run(path, ["kim"])          # the folder cannot be written: checked only
    finally:
        path.parent.chmod(0o700)
    assert done.code == 0 and "All checks passed." in done.text and "The request above" not in done.text
    assert f"The earlier request in {sheet} could not be replaced" in done.said and "It is out of date." in done.said


def test_passing_is_not_said_of_what_the_wizard_cannot_ask(home):
    """Semantic Search opens only to a user's own sign-in: the check sees that Knox is there, and no more."""
    path = home / "conf/mcp/cloudera-mcp.env"
    services = ["", "impala1.corp.test,impala2.corp.test", "", "", "ranger1.corp.test", "", "atlas1.corp.test", "y", "", ""]
    done = run(path, [*BACKEND, *TRUST, *CALLERS, *services, "kim", *SERVING, *FILES, *WRITE])
    assert done.code == 0 and not done.left, done.text
    assert "All checks passed." not in done.text and "The checks that were run passed." in done.text
    assert "Signing in to Semantic Search was not checked" in done.said and "Impersonation was not checked" not in done.text
    path.with_name("cluster-request.txt").write_text("of an earlier run\n")
    korean = run(path, ["", ""], language="ko")          # checked only, and no user either
    sheet = path.with_name("cluster-request.txt").read_text()
    assert korean.code == 0 and "모든 확인을 통과했습니다." not in korean.text and "실행한 확인은 통과했습니다." in korean.text
    assert "확인하지 않은 것: Impala, Ranger, Atlas가 서버의 사용자 대리를 허용하는지 (아이디를 넣지 않음); Semantic Search 로그인" in " ".join(sheet.split())
    assert max(flow.wide(line) for line in sheet.splitlines()) <= 100 and len(sheet.splitlines()) > 2          # a document: folded, and not to this terminal
    down = run(path, ["", "kim"], Made(down={"search"}))          # Knox does not answer: that is the trouble to name, not what was left unasked
    assert down.code == 1 and "Signing in to Semantic Search was not checked" not in down.said


def test_a_service_that_goes_away_when_asked_for_a_user_is_not_put_down_to_the_proxy_user_setting(home):
    class Late(Made):          # answers the server itself, and not the question after it
        def services(self, settings, user=""):
            found = super().services(settings, user)
            return [Finding(FAILED, finding.what, f"could not reach {finding.what.split()[-1]}: {self.how}") if user and finding.what.startswith(self.late) else finding
                    for finding in found]
    path = home / "conf/mcp/cloudera-mcp.env"
    made = Late()
    made.late, made.how = "Atlas", "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"
    done = run(path, a_site(), made)
    sheet = path.with_name("cluster-request.txt").read_text()
    assert done.code == 1 and "Its certificate is not trusted" in sheet and "Atlas does not allow the server to impersonate users" not in sheet
    assert "Did not answer when asked for kim: Atlas." in done.said and "Not allowed yet by" not in done.text
    shutil.copy(EXAMPLE, path)
    made = Late()
    made.late, made.how = "Atlas", "timed out"
    done = run(path, a_site(), made)
    sheet = path.with_name("cluster-request.txt").read_text()
    assert done.code == 1 and "The server could not reach it" in sheet and "Atlas does not allow the server to impersonate users" not in sheet
    assert "Checked: Atlas atlas1.corp.test:31443 (for kim)" in sheet
    assert "Did not answer when asked for kim: Atlas. That is not a refusal" in done.said and "Not allowed yet by" not in done.text
    # one coordinator that does not answer does not hide that the other refuses
    shutil.copy(EXAMPLE, path)
    made = Late(refuses={"impala"})
    made.late, made.how = "Impala impala1", "timed out"
    done = run(path, a_site(), made)
    sheet = path.with_name("cluster-request.txt").read_text()
    assert done.code == 1 and "Impala does not allow the server to impersonate users" in sheet and "Checked: Impala impala2.corp.test:28000 (for kim)" in sheet
    assert "Not allowed yet by: Impala." in done.text and "Did not answer when asked" not in done.text


def test_enter_keeps_what_a_site_in_use_wrote(home):
    """Enter gave a Knox address written without a port Knox's usual one, and made 127.0.0.1 of ::1."""
    path = home / "conf/mcp/cloudera-mcp.env"
    assert run(path, [*BACKEND, *TRUST, *CALLERS, *SERVICES, "kim", *SERVING, "n", *WRITE]).code == 0          # log/ and run/: no
    text = path.read_text()
    assert text.count("https://knox1.corp.test:8443/gateway/") == 1 and text.count("MCP_HOST=127.0.0.1") == 1
    path.write_text(text.replace("https://knox1.corp.test:8443/gateway/", "https://knox1.corp.test/gateway/").replace("MCP_HOST=127.0.0.1", "MCP_HOST=::1"))
    first = envfile.values(path.read_text())
    assert "AUDIT_LOG" not in first and "KRB_CCACHE" not in first and first["MCP_HOST"] == "::1"
    start = ["2", "", "", "", ""]          # ask again; Kerberos; keytab; bundle; Knox and LDAP
    rest = [*[""] * 4, *[""] * 8, "kim", "", "", "n", ""]          # the directory; the services; the user; port; this machine only; log/ and run/: no; write
    done = run(path, [*start, "", "", *rest])          # Knox's address and the topology as they are offered
    assert done.code == 0 and not done.left, done.text
    assert envfile.values(path.read_text()) == first and "(changed)" not in done.text and "(new)" not in done.text
    assert "[knox1.corp.test:443]" in done.text and "this machine only (::1)" in done.text
    # another topology at the same address: the address stays as the file writes it
    done = run(path, [*start, "", "kt-kerberos", *rest])
    assert done.code == 0 and not done.left, done.text
    assert envfile.values(path.read_text())["KNOX_JWKS_URL"] == "https://knox1.corp.test/gateway/kt-kerberos/knoxtoken/api/v1/jwks.json"
    # a host typed alone gets Knox's usual port, as on a new site
    done = run(path, [*start, "knox2.corp.test", "", *rest])
    assert done.code == 0 and not done.left, done.text
    assert envfile.values(path.read_text())["KNOX_JWKS_URL"] == "https://knox2.corp.test:8443/gateway/kt-kerberos/knoxtoken/api/v1/jwks.json"
    # clients on other machines, and then not any more: the address that took them all does not stay
    assert run(path, [*start, "", "", *[""] * 4, *[""] * 8, "kim", "", "y", "-", "n", ""]).code == 0 and envfile.values(path.read_text())["MCP_HOST"] == "0.0.0.0"
    done = run(path, [*start, "", "", *[""] * 4, *[""] * 8, "kim", "", "n", "n", ""])
    assert done.code == 0 and not done.left and envfile.values(path.read_text())["MCP_HOST"] == "127.0.0.1", done.text
    # log/ and run/ are offered wherever they are not set: Enter takes them, and the list before the writing marks them
    assert "AUDIT_LOG" not in envfile.values(path.read_text())
    done = run(path, [*start, "", "", *[""] * 4, *[""] * 8, "kim", "", "", "", ""])
    assert done.code == 0 and not done.left, done.text
    assert f"AUDIT_LOG={home / 'log/mcp-audit.jsonl'}   (new)" in done.text and f"KRB_CCACHE={home / 'run/krb5cc_mcp'}   (new)" in done.text


def test_a_sign_in_changed_to_kerberos_gets_a_place_for_its_ticket(home):
    """The place is offered wherever it is not set, and Enter takes it. A file does not say whether the site left it out
    or was never asked, and without it the ticket goes under the account's home: the account the manual describes
    cannot write there, and the server does not start."""
    path = home / "conf/mcp/cloudera-mcp.env"
    answers = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE]
    assert run(path, answers, Made(password="right-one"), secrets=["right-one"]).code == 0
    assert "KRB_CCACHE" not in envfile.values(path.read_text()) and "AUDIT_LOG" in envfile.values(path.read_text())
    again = ["2", "1", "", "", *[""] * 7, *[""] * 8, "kim", "", "", "", ""]          # ask again; Kerberos; the keytab; the bundle; the rest as it is; run/; write
    done = run(path, again)
    assert done.code == 0 and not done.left, done.text
    assert envfile.values(path.read_text())["KRB_CCACHE"] == str(home / "run/krb5cc_mcp") and f"KRB_CCACHE={home / 'run/krb5cc_mcp'}   (new)" in done.text


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_ticket_folder_that_cannot_be_made_is_said_after_the_first_step(home):
    """It was said at step 7, after every answer in between."""
    path = home / "conf/mcp/cloudera-mcp.env"
    assert run(path, a_site()).code == 0
    closed, ticket = home / "closed", f"KRB_CCACHE={home / 'run/krb5cc_mcp'}"
    closed.mkdir()
    assert path.read_text().count(ticket) == 1
    path.write_text(path.read_text().replace(ticket, f"KRB_CCACHE={closed}/var/krb5cc"))
    written = path.read_text()
    closed.chmod(0o500)
    try:
        done = run(path, ["2", "", "", "n"])          # ask again; Kerberos; the keytab; do not look again
        assert done.code == 2 and f"This file goes there: {closed}/var/krb5cc" in done.text, done.text
        assert "[1/8]" in done.text and "[2/8]" not in done.text and path.read_text() == written
        # A site that signs in with a password has no ticket file: a line left over is not looked at, and is switched off
        shutil.copy(EXAMPLE, path)
        answers = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE]
        assert run(path, answers, Made(password="right-one"), secrets=["right-one"]).code == 0
        path.write_text(path.read_text() + f"KRB_CCACHE={closed}/var/krb5cc\n")
        again = ["2", "", "", "", "", *[""] * 7, *[""] * 8, "kim", "", "", ""]          # ask again; a password; the account; keep the password; the rest as it is
        done = run(path, again, Made(password="right-one"))
    finally:
        closed.chmod(0o700)
    assert done.code == 0 and not done.left and "cannot write here" not in done.text, done.text
    assert "KRB_CCACHE" not in envfile.values(path.read_text()) and "# KRB_CCACHE   (switched off)" in done.text


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_place_the_server_cannot_write_in_stops_it_with_a_sentence(home, monkeypatch, caplog):
    """A log/ that is there and closed to the server's account ended in a traceback, when the server started and in
    --check: so did a home folder the ticket's own folder cannot be made in, where no KRB_CCACHE is set. The wizard
    does not look at these (it may be run by another account than the server's): the server says it."""
    closed = home / "closed"
    basic = {"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa1.corp.test", "LDAP_USER_DN_PATTERN": "uid={user},dc=corp,dc=test", "IMPALA_HOSTS": "impala1.corp.test",
             "BACKEND_AUTH": "basic", "BACKEND_USER": "svc_mcp", "BACKEND_PASSWORD": "s3cret", "AUDIT_LOG": str(closed / "mcp-audit.jsonl")}
    kerberos = {name: value for name, value in basic.items() if name not in ("BACKEND_USER", "BACKEND_PASSWORD", "AUDIT_LOG")}
    kerberos.update(BACKEND_AUTH="kerberos", KRB_KEYTAB=str(home / "secrets/mcpclient.keytab"), KRB_PRINCIPAL="mcpclient@CORP.TEST")
    for name in {**basic, **kerberos, "KRB_CCACHE": ""}:          # what the shell exports does not stand in for the file's
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(closed))          # the account's home: a file does not override what the process was started with
    monkeypatch.setattr(server_module.diagnose, "run", lambda *more, **named: pytest.fail("the cluster was asked"))
    env, before, audit = home / "server.env", dict(os.environ), logging.getLogger("cloudera_mcp.audit")
    passes_on = audit.propagate
    closed.mkdir(mode=0o500)
    try:
        for values in (basic, kerberos):
            assert flow.problems_of(values, set(flow.MANAGED)) == []          # not a thing the settings can say without writing
            env.write_text("".join(f"{name}={value}\n" for name, value in values.items()))
            try:
                assert server_module.main(["--env-file", str(env), "--check"]) == 2          # no traceback
            finally:          # what the server read from the file does not stay, for the next one or for the tests after this
                os.environ.clear()
                os.environ.update(before)
    finally:
        closed.chmod(0o700)
        audit.propagate = passes_on
    assert f"configuration: AUDIT_LOG: the file cannot be opened for writing (Permission denied): {closed / 'mcp-audit.jsonl'}" in caplog.text
    assert f"configuration: KRB_CCACHE is not set, and the folder the ticket goes to without it cannot be made (Permission denied): {closed / '.cloudera-mcp'}" in caplog.text


def test_outside_the_standard_layout_step_7_names_what_it_leaves(home, tmp_path_factory):
    """It said that AUDIT_LOG and KRB_CCACHE stay as they are. With a password there is no ticket file, and step 1
    switches off a KRB_CCACHE line that was left in the file."""
    bundle, keytab = str(home / "conf/ca-bundle.pem"), str(home / "secrets/mcpclient.keytab")
    with_password = ["2", "svc_mcp", bundle, *BASIC_CALLERS, *SERVICES, "kim", *SERVING, *WRITE]          # no question in step 7
    with_keytab = ["", keytab, bundle, *CALLERS, *SERVICES, "kim", *SERVING, *WRITE]
    expected = {("password", "en"): "so AUDIT_LOG stays as it is.", ("password", "ko"): "있지 않아 AUDIT_LOG는 그대로 둡니다.",
                ("keytab", "en"): "so these stay as they are: AUDIT_LOG, KRB_CCACHE.", ("keytab", "ko"): "있지 않아 AUDIT_LOG, KRB_CCACHE는 그대로 둡니다."}
    for (kind, language), sentence in expected.items():
        path = tmp_path_factory.mktemp("elsewhere") / "cloudera-mcp.env"          # no home folder around it
        shutil.copy(EXAMPLE, path)
        if kind == "password":
            done = run(path, with_password, Made(password="right-one"), language=language, secrets=["right-one"])
        else:
            done = run(path, with_keytab, language=language)
        assert done.code == 0 and not done.left, done.text
        step = done.said.split("[7/8]")[1].split("[8/8]")[0]
        assert sentence in step and ("KRB_CCACHE" in step) == (kind == "keytab"), step


def test_step_7_asks_about_what_it_would_set(home):
    """It asked about the audit log and the Kerberos ticket in one sentence, also where it would set only one of them:
    a server that signs in with a password has no ticket. Seen on a cluster, with a password typed."""
    path = home / "conf/mcp/cloudera-mcp.env"

    def step_7(done) -> str:
        return done.said.split("[7/8]")[1].split("[8/8]")[0]

    with_password = ["2", "svc_mcp", *TRUST, *BASIC_CALLERS, *SERVICES, "kim", *SERVING, *FILES, *WRITE]
    for language, question in (("en", f"Keep the audit log in log/, under {home}? [Y/n]"), ("ko", f"감사 로그를 log/에 둘까요 ({home} 아래)? [Y/n]")):
        shutil.copy(EXAMPLE, path)
        done = run(path, with_password, Made(password="right-one"), language=language, secrets=["right-one"])
        assert done.code == 0 and not done.left, done.text
        assert question in step_7(done) and "Kerberos" not in step_7(done), step_7(done)
        assert settings_in(path).audit_log == str(home / "log/mcp-audit.jsonl") and not settings_in(path).krb_ccache
    shutil.copy(EXAMPLE, path)
    done = run(path, a_site())
    assert done.code == 0 and f"Keep the audit log in log/ and the server's Kerberos ticket in run/, under {home}? [Y/n]" in step_7(done)
    # The audit log has its place, the ticket has none: as after a site that had left the ticket out
    ticket = f"KRB_CCACHE={home / 'run/krb5cc_mcp'}"
    assert path.read_text().count(ticket) == 1
    path.write_text(path.read_text().replace(ticket, "# " + ticket))
    without = path.read_text()
    for language, question in (("en", f"Keep the server's Kerberos ticket in run/, under {home}? [Y/n]"),
                               ("ko", f"서버의 Kerberos 티켓을 run/에 둘까요 ({home} 아래)? [Y/n]")):
        path.write_text(without)
        assert not settings_in(path).krb_ccache
        done = run(path, ["2", *[""] * 40], language=language)          # ask again; Enter at every question
        assert done.code == 0 and question in step_7(done) and f"AUDIT_LOG={home / 'log/mcp-audit.jsonl'}" in step_7(done), done.text
        assert step_7(done).count("log/") == 1          # in the line that shows where the audit log is, not in the question
        assert settings_in(path).krb_ccache == str(home / "run/krb5cc_mcp")


def test_setup_is_a_word_of_the_same_command(monkeypatch):
    got = []
    monkeypatch.setattr(flow, "main", lambda argv: got.append(argv) or 0)
    from cloudera_mcp import wizard
    monkeypatch.setattr(wizard, "main", flow.main)
    assert server_module.main(["setup", "--lang", "ko"]) == 0 and got == [["--lang", "ko"]]
