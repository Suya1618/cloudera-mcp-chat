"""`cloudera-mcp --check`: what it asks, as whom, and how it reports."""
import pytest
import requests

from cloudera_mcp import diagnose, server as server_module
from cloudera_mcp.clients import rest
from cloudera_mcp.settings import Settings
from cloudera_mcp.clients.rest import ClusterHttp
from cloudera_mcp.errors import UpstreamError
from cloudera_mcp.clients.impala import Impala


class Coordinators:
    """Impala as --check sees it: each coordinator says whom it runs a session as."""

    def __init__(self, down=(), delegates=True):
        self.down, self.delegates, self.asked = set(down), delegates, []

    def probe(self, host, user=""):
        self.asked.append((host, user))
        if host in self.down:
            raise RuntimeError(f"[Errno 111] Connection refused\n  to {host}")
        if user and not self.delegates:
            raise RuntimeError(f"User 'svc@EXAMPLE.COM' is not authorized to delegate to '{user}'.")
        return (user or "svc@EXAMPLE.COM"), "impalad version 4.5.0"


class Rest:
    """Ranger and Atlas as --check sees them."""

    def __init__(self, honours_do_as=True, atlas_status=200):
        self.honours_do_as, self.atlas_status, self.asked = honours_do_as, atlas_status, []

    def probe(self, base_url, path, user=""):
        self.asked.append((path, user))
        acting = user if (user and self.honours_do_as) else "svc"
        if path == "service/users/profile":
            return {"loginId": acting}
        if self.atlas_status != 200:
            raise UpstreamError(self.atlas_status, "Service Unavailable")
        return {"userName": acting} if path.endswith("/session") else {"Version": "2.4.0"}


class Ticket:
    principal, keytab = "svc@EXAMPLE.COM", "/etc/security/svc.keytab"

    def __init__(self, works=True):
        self.works = works

    def ensure(self, force=False):
        if not self.works:
            raise RuntimeError("kinit failed for svc@EXAMPLE.COM with /etc/security/svc.keytab: Key table file not found")


class Callers:
    knox = ldap = oauth = None


@pytest.fixture
def settings(monkeypatch):
    for key, value in {"CALLER_AUTH": "none", "DEV_USER": "dev", "BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw",
                       "IMPALA_HOSTS": "impala1.example,impala2.example", "RANGER_URL": "https://ranger.example:6182",
                       "ATLAS_URL": "https://atlas.example:31443"}.items():
        monkeypatch.setenv(key, value)
    return Settings()


def states(found) -> dict:
    return {finding.what: finding.state for finding in found}


def test_without_a_user_the_services_are_asked_as_the_server_itself_and_delegation_is_left_open(settings):
    impala, rest = Coordinators(), Rest()
    found = diagnose.run(settings, Ticket(), Callers(), impala, rest)
    assert states(found) == {"Kerberos": "ok", "Impala impala1.example:28000": "ok", "Impala impala2.example:28000": "ok",
                             "Ranger ranger.example:6182": "ok", "Atlas atlas.example:31443": "ok", "acting for a user": "note"}
    assert impala.asked == [("impala1.example", ""), ("impala2.example", "")] and {user for _, user in rest.asked} == {""}
    assert diagnose.passed(found) and "--check-user" in found[-1].detail
    text = diagnose.report(found)
    assert "ok      Impala impala1.example:28000  answers as the server itself, runs as svc@EXAMPLE.COM (impalad version 4.5.0)" in text
    assert "ok      Atlas atlas.example:31443     answers as the server itself, runs as svc (2.4.0)" in text


def test_with_a_user_every_service_must_run_the_request_as_that_user(settings):
    impala, rest = Coordinators(), Rest()
    found = diagnose.run(settings, None, Callers(), impala, rest, "analyst")
    assert diagnose.passed(found) and "acting for a user" not in states(found)
    assert {user for _, user in impala.asked} == {"analyst"} and {user for _, user in rest.asked} == {"analyst"}
    assert "answers for analyst, runs as analyst" in diagnose.report(found)

    found = diagnose.run(settings, None, Callers(), Coordinators(delegates=False), Rest(honours_do_as=False), "analyst")
    assert not diagnose.passed(found)
    by_name = {finding.what: finding.detail for finding in found}
    assert "not authorized to delegate to 'analyst'" in by_name["Impala impala1.example:28000"]
    assert by_name["Ranger ranger.example:6182"] == "Ranger ran the request as 'svc', not as analyst: it does not honour doAs from this server"
    assert "Atlas ran the request as 'svc', not as analyst" in by_name["Atlas atlas.example:31443"]


def test_one_coordinator_down_fails_the_check_and_says_which(settings):
    found = diagnose.run(settings, None, Callers(), Coordinators(down={"impala2.example"}), Rest(atlas_status=503))
    assert states(found)["Impala impala1.example:28000"] == "ok" and states(found)["Impala impala2.example:28000"] == "FAILED"
    assert states(found)["Atlas atlas.example:31443"] == "FAILED" and not diagnose.passed(found)
    assert "\n" not in [finding.detail for finding in found if finding.what.startswith("Impala impala2")][0]   # one line each


def test_without_a_ticket_the_services_are_not_asked(settings):
    impala, rest = Coordinators(), Rest()
    found = diagnose.run(settings, Ticket(works=False), Callers(), impala, rest)
    assert states(found)["Kerberos"] == "FAILED" and states(found)["services"] == "note" and not diagnose.passed(found)
    assert impala.asked == [] and rest.asked == []
    assert "Key table file not found" in found[0].detail


def test_a_check_user_that_cannot_be_one_is_refused_before_anything_is_asked(settings, monkeypatch):
    impala = Coordinators()
    assert not diagnose.passed(diagnose.run(settings, None, Callers(), impala, Rest(), "a b;c")) and impala.asked == []
    monkeypatch.setenv("IMPERSONATE", "false")
    found = diagnose.run(Settings(), None, Callers(), impala, Rest(), "analyst")
    assert not diagnose.passed(found) and "IMPERSONATE is false" in found[0].detail and impala.asked == []


@pytest.mark.parametrize("status,passes,says", [(401, True, "asks for a credential"), (404, False, "no such topology or service"),
                                                (200, False, "not protected by Knox sign-in"), (500, False, "HTTP 500")])
def test_semantic_search_is_only_checked_for_knox_being_there(settings, monkeypatch, status, passes, says):
    monkeypatch.setenv("CALLER_AUTH", "ldap")
    monkeypatch.setenv("LDAP_URL", "ldaps://ipa:636")
    monkeypatch.setenv("LDAP_USER_DN_PATTERN", "uid={user},cn=users,dc=x")
    monkeypatch.setenv("SEMANTIC_SEARCH_URL", "https://knox.example:8443/gateway/cdp-proxy-api/opensearch")
    sent = []

    class Answer:
        status_code = status

    def get(url, **more):
        sent.append((url, more))
        return Answer()
    monkeypatch.setattr(diagnose.requests, "get", get)
    found = diagnose.run(Settings(), None, Callers(), None, None)
    finding = next(finding for finding in found if finding.what == "Semantic Search knox.example:8443")
    assert (finding.state == "ok") is passes and says in finding.detail
    assert sent[0][0].endswith("/opensearch/") and "headers" not in sent[0][1] and "auth" not in sent[0][1]   # no credential is sent
    assert found[-1].what == "Semantic Search sign-in" and found[-1].state == "note"

    def unreachable(url, **more):
        raise requests.ConnectionError("Name or service not known")
    monkeypatch.setattr(diagnose.requests, "get", unreachable)
    finding = next(finding for finding in diagnose.run(Settings(), None, Callers(), None, None) if finding.what.startswith("Semantic Search knox"))
    assert finding.state == "FAILED" and "could not reach" in finding.detail


# ── the pieces the check stands on ──────────────────────────────────────────────────────────────────
def test_the_tools_never_fall_back_to_the_servers_own_account(settings, monkeypatch):
    client = ClusterHttp(settings)
    with pytest.raises(RuntimeError, match="no user"):
        client.request("GET", "https://ranger.example:6182", "service/x", "")
    with pytest.raises(RuntimeError, match="no user"):
        Impala(settings).open_session("")
    assert Impala(settings).http_path("") == "cliservice" and Impala(settings).http_path("analyst") == "cliservice?doAs=analyst"

    sent = []

    class Session:
        def request(self, method, url, **more):
            sent.append((method, url, more["params"]))
            return type("Answer", (), {"status_code": 200, "content": b"{}", "json": lambda self: {"loginId": "svc"}})()
    client._local.session = Session()
    assert client.probe("https://ranger.example:6182", "service/users/profile") == {"loginId": "svc"}
    assert client.probe("https://ranger.example:6182", "service/users/profile", "analyst")
    assert sent == [("GET", "https://ranger.example:6182/service/users/profile", {}),
                    ("GET", "https://ranger.example:6182/service/users/profile", {"doAs": "analyst"})]


def test_a_ticket_that_was_removed_is_fetched_again_before_the_call(settings, monkeypatch):
    monkeypatch.setenv("BACKEND_AUTH", "kerberos")
    monkeypatch.setenv("KRB_KEYTAB", "/etc/security/svc.keytab")
    monkeypatch.setenv("KRB_PRINCIPAL", "svc@EXAMPLE.COM")
    renewed, tokens = [], iter([RuntimeError("No Kerberos credentials available"), "abc"])

    class Renewing:
        def ensure(self, force=False):
            renewed.append(force)

    def token(service, host):
        made = next(tokens)
        if isinstance(made, Exception):
            raise made
        return made
    monkeypatch.setattr(rest, "spnego_token", token)
    assert ClusterHttp(Settings(), Renewing())._auth_header("https://ranger.example:6182/service/x") == "Negotiate abc"
    assert renewed == [False, True]


def test_a_service_name_kerberos_does_not_know_is_reported_with_the_name_and_the_reason(monkeypatch):
    monkeypatch.setenv("KRB_KEYTAB", "/etc/security/svc.keytab")
    monkeypatch.setenv("KRB_PRINCIPAL", "svc@EXAMPLE.COM")

    class Renewing:
        def ensure(self, force=False):
            pass

    def token(service, host):   # the shape the kerberos package raises
        raise Exception(("Unspecified GSS failure.  Minor code may provide more information", 851968),
                        ("Server HTTP/atlas-lb.example@EXAMPLE.COM not found in Kerberos database", -1765328377))
    monkeypatch.setattr(rest, "spnego_token", token)
    with pytest.raises(UpstreamError) as refused:
        ClusterHttp(Settings(), Renewing())._auth_header("https://atlas-lb.example:31443/api/atlas/v2/types")
    message = str(refused.value)
    assert "no Kerberos ticket for the service HTTP/atlas-lb.example" in message
    assert "not found in Kerberos database" in message
    assert "851968" not in message and "Minor code" not in message


def test_the_command_prints_one_line_per_finding_and_its_exit_code_tells_the_outcome(settings, monkeypatch, capsys, tmp_path):
    env = tmp_path / "mcp.env"
    env.write_text("")
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: Coordinators(down={"impala2.example"}))
    monkeypatch.setattr(server_module, "ClusterHttp", lambda settings, kerberos: Rest())
    assert server_module.main(["--env-file", str(env), "--check"]) == 1
    out = capsys.readouterr().out
    assert "FAILED  Impala impala2.example:28000" in out and out.rstrip().endswith("check FAILED")

    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: Coordinators())
    assert server_module.main(["--env-file", str(env), "--check-user", "analyst"]) == 0      # --check-user alone is a check too
    out = capsys.readouterr().out
    assert "answers for analyst, runs as analyst" in out and out.rstrip().endswith("check passed")


def test_a_check_keeps_its_ticket_apart_from_a_running_servers(monkeypatch, tmp_path):
    from cloudera_mcp.auth.backend import KerberosIdentity
    for key, value in {"BACKEND_AUTH": "kerberos", "KRB_KEYTAB": "/etc/security/svc.keytab", "KRB_PRINCIPAL": "svc@EXAMPLE.COM",
                       "KRB_CCACHE": str(tmp_path / "krb5cc_mcp")}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("KRB5CCNAME", "")
    running, checking = KerberosIdentity(Settings()), KerberosIdentity(Settings(), ".check")
    assert running.ccache == str(tmp_path / "krb5cc_mcp") and checking.ccache == str(tmp_path / "krb5cc_mcp.check")
    (tmp_path / "krb5cc_mcp").write_text("the running server's ticket")
    checking.cleanup()
    assert (tmp_path / "krb5cc_mcp").exists()


def test_the_check_says_whether_the_sign_in_servers_keys_can_be_had(settings, monkeypatch):
    class SignIn:
        def __init__(self, reachable):
            self.reachable = reachable

        def warm(self):
            if not self.reachable:
                raise RuntimeError("the sign-in server's keys could not be found from OAUTH_ISSUER")
            return ["key-1", "key-2"]

    class OAuthCallers(Callers):
        pass

    monkeypatch.setattr(settings, "oauth_issuer", "https://login.example.com/realms/corp")
    OAuthCallers.oauth = SignIn(True)
    found = diagnose.run(settings, None, OAuthCallers(), Coordinators(), Rest())
    assert diagnose.passed(found)
    finding = next(finding for finding in found if finding.what == "Sign-in server keys")
    assert finding.detail == "https://login.example.com/realms/corp, key ids: key-1, key-2"
    OAuthCallers.oauth = SignIn(False)
    found = diagnose.run(settings, None, OAuthCallers(), Coordinators(), Rest())
    assert not diagnose.passed(found) and states(found)["Sign-in server keys"] == "FAILED"
