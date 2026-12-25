"""What stands between a request and the tools: sign-in, its limits, the call limit, and the addresses that answer
without a credential."""
import json

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

from cloudera_mcp import server as server_module
from cloudera_mcp.settings import Settings
from cloudera_mcp.auth.context import current_credential, current_user
from cloudera_mcp.auth.knox import KnoxVerifier
from cloudera_mcp.auth.ldap import FailureThrottle, LdapAuthenticator
from cloudera_mcp.errors import AuthError, AuthThrottled, AuthUnavailable, QueryRejected
from cloudera_mcp.sql.guard import LONGEST_STATEMENT, check_read_only
from cloudera_mcp.tools.toolbox import RateLimit

from conftest import basic
from test_audit import lines
from test_server import FakeHttp, FakeImpala, call, rpc


def serve(monkeypatch, jwks_file=None, **env):
    settings = {"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa:636", "LDAP_USER_DN_PATTERN": "uid={user},cn=users,dc=x",
                "BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw", "IMPALA_HOSTS": "impala.example",
                "RANGER_URL": "https://ranger.example:6182", "ATLAS_URL": "https://atlas.example:31443", **env}
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: FakeImpala())
    monkeypatch.setattr(server_module, "ClusterHttp", lambda settings, kerberos: FakeHttp())
    built = server_module.build(Settings())
    binds = []

    def bind(user, password):
        binds.append(user)
        if password == "down":
            raise AuthUnavailable("LDAP unavailable")
        if password != "right":
            raise AuthError("bind failed")
    if built.authenticator.ldap:
        built.authenticator.ldap._bind = bind
    return built, binds


# ── the call limit ──────────────────────────────────────────────────────────────────────────────
def test_calls_are_counted_per_user_over_the_last_minute():
    limit = RateLimit(2)
    assert [limit.allow("a", now) for now in (0, 1, 2)] == [True, True, False]
    assert limit.allow("b", 2)                       # another user has their own count
    assert not limit.allow("a", 59.9) and limit.allow("a", 60.1) and not limit.allow("a", 60.2)   # the first call has left the minute
    assert all(RateLimit(0).allow("a", 0) for _ in range(1000))


def test_a_user_over_the_call_limit_is_refused_with_a_code_and_others_are_not(monkeypatch, caplog):
    built, _ = serve(monkeypatch, RATE_LIMIT_PER_MINUTE="2")
    with TestClient(built.app) as client, caplog.at_level("INFO", logger="cloudera_mcp.audit"):
        for _ in range(2):
            result, _ = call(client, "whoami", {}, basic("advisor", "right"))
            assert not result.get("isError")
        result, _ = call(client, "whoami", {}, basic("advisor", "right"))
        assert result["isError"] and result["content"][0]["text"].endswith("refused[server.rate_limited]: 요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.")
        result, _ = call(client, "whoami", {}, basic("planner", "right"))
        assert not result.get("isError")
    last_of_advisor = [line for line in lines(caplog) if line.get("user") == "advisor"][-1]
    assert (last_of_advisor["outcome"], last_of_advisor["code"]) == ("limited", "server.rate_limited")


def test_tools_are_switched_off_by_name_or_by_pattern(monkeypatch):
    built, _ = serve(monkeypatch, DISABLED_TOOLS="ranger_*, atlas_get_lineage")
    assert not [tool for tool in built.tools if tool.startswith("ranger_")] and "atlas_get_lineage" not in built.tools
    assert "atlas_get_entity" in built.tools and "impala_execute_query" in built.tools
    monkeypatch.setenv("DISABLED_TOOLS", "ranger_*,kudu_*")
    with pytest.raises(ValueError, match="kudu_\\*"):
        server_module.build(Settings())


# ── statements ──────────────────────────────────────────────────────────────────────────────────
def test_a_statement_too_long_to_be_a_question_is_refused_before_it_is_read():
    with pytest.raises(QueryRejected, match="longer than"):
        check_read_only("select 1 /* " + "x" * LONGEST_STATEMENT + " */")
    assert check_read_only("select " + ", ".join(["1"] * 1000)).startswith("select 1, 1")


@pytest.mark.parametrize("sql", [
    "WITH x AS (SELECT '/*' c) INSERT INTO t SELECT c FROM x -- */",       # a comment opener inside a string hides nothing
    "SELECT 1; -- \n DROP TABLE t",
    "SELECT 1 /* ; */ ; DELETE FROM t",
    "/* SELECT */ DROP TABLE t",
    "SELECT * FROM t; SELECT * FROM u",
    "WITH x AS (SELECT 1) \n UPSERT INTO t SELECT * FROM x",
    "INSERT INTO t SELECT 1",
    "select 1 union all select 2 ; truncate table t",
    "ＤＲＯＰ TABLE t",                                                     # full-width letters are not a keyword, nor a query
    "COMPUTE STATS t",
    "SET MEM_LIMIT=1g",
    "USE other_db",
])
def test_statements_that_try_to_get_a_write_past_the_check_are_refused(sql):
    with pytest.raises(QueryRejected):
        check_read_only(sql)


@pytest.mark.parametrize("sql", [
    "SELECT ';' AS semicolon, '--' AS dashes, '/* x */' AS stars FROM t",
    "SELECT `drop`, `delete` FROM t WHERE note = 'insert into'",
    "-- 주석\nSELECT 1",
    "SELECT 1 -- drop table t",
    "WITH recent AS (SELECT * FROM t WHERE d >= '2026-01-01') SELECT count(*) FROM recent;",
])
def test_statements_that_only_look_like_a_write_are_let_through(sql):
    assert check_read_only(sql)


# ── sign-in ─────────────────────────────────────────────────────────────────────────────────────
def test_wrong_passwords_are_counted_by_user_name_within_the_window():
    throttle = FailureThrottle(limit=3, window=300)
    for at in (0, 10, 20):
        assert throttle.wait("advisor", at) == 0
        throttle.failed("advisor", at)
    assert throttle.wait("advisor", 21) == 280 and throttle.wait("planner", 21) == 0      # until the first of the three is 300 seconds old
    assert throttle.wait("advisor", 300.5) == 0                                            # then two remain: one more try
    off = FailureThrottle(limit=0, window=300)
    for at in range(50):
        off.failed("advisor", at)
    assert off.wait("advisor", 50) == 0


class Directory(LdapAuthenticator):
    def __init__(self, settings):
        super().__init__(settings)
        self.asked = 0

    def _bind(self, user, password):
        self.asked += 1
        if password == "down":
            raise AuthUnavailable("LDAP unavailable")
        if password != "right":
            raise AuthError("bind failed")


@pytest.fixture
def directory(monkeypatch):
    for key, value in {"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa:636", "LDAP_USER_DN_PATTERN": "uid={user},cn=users,dc=x",
                       "AUTH_FAILURE_LIMIT": "3"}.items():
        monkeypatch.setenv(key, value)
    return Directory(Settings())


def test_after_too_many_wrong_passwords_the_directory_is_no_longer_asked(directory):
    for _ in range(3):
        with pytest.raises(AuthError):
            directory.verify("advisor", "guess")
    assert directory.asked == 3
    with pytest.raises(AuthThrottled) as refused:
        directory.verify("advisor", "right")          # even the right password waits: the name is closed, not the guess
    assert directory.asked == 3 and 0 < refused.value.retry_after <= 301
    assert directory.verify("planner", "right") == "planner"   # other names are not affected


def test_a_person_already_signed_in_keeps_working_while_their_name_is_guessed_at(directory):
    assert directory.verify("advisor", "right") == "advisor"
    for _ in range(3):
        with pytest.raises(AuthError):
            directory.verify("advisor", "guess")
    assert directory.verify("advisor", "right") == "advisor" and directory.asked == 4     # from the remembered sign-in


def test_a_directory_that_does_not_answer_is_not_counted_as_a_wrong_password(directory):
    for _ in range(5):
        with pytest.raises(AuthUnavailable):
            directory.verify("advisor", "down")
    assert directory.verify("advisor", "right") == "advisor" and directory.asked == 6


def test_a_closed_name_gets_429_with_the_time_to_wait_and_is_recorded(monkeypatch, caplog):
    built, binds = serve(monkeypatch, AUTH_FAILURE_LIMIT="2")
    with TestClient(built.app) as client, caplog.at_level("INFO", logger="cloudera_mcp.audit"):
        for _ in range(2):
            assert rpc(client, "tools/list", None, basic("advisor", "guess")).status_code == 401
        refused = rpc(client, "tools/list", None, basic("advisor", "right"))
        assert refused.status_code == 429 and 0 < int(refused.headers["retry-after"]) <= 301
        assert refused.json() == {"error": "too many failed sign-ins; try again later"} and len(binds) == 2
        assert rpc(client, "tools/list", None, basic("planner", "right")).status_code == 200
    rejected = [line for line in lines(caplog) if line["event"] == "auth_rejected"]
    assert len(rejected) == 3 and "too many failed sign-ins for advisor" in rejected[-1]["reason"]
    assert "guess" not in caplog.text and "right" not in caplog.text


def test_the_credential_is_kept_for_the_request_only_when_semantic_search_needs_it(monkeypatch):
    seen = {}

    async def tool_side(scope, receive, send):
        seen.update(user=current_user.get(), credential=current_credential.get())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    from cloudera_mcp.auth.caller import AuthMiddleware, Authenticator
    for search_url, kept in (("", ""), ("https://knox.example:8443/gateway/cdp-proxy-api/opensearch", basic("advisor", "right"))):
        for key, value in {"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa:636", "LDAP_USER_DN_PATTERN": "uid={user},cn=users,dc=x",
                           "SEMANTIC_SEARCH_URL": search_url}.items():
            monkeypatch.setenv(key, value)
        settings = Settings()
        authenticator = Authenticator(settings)
        authenticator.ldap._bind = lambda user, password: None
        client = TestClient(AuthMiddleware(tool_side, settings, authenticator))
        assert client.post("/mcp", headers={"Authorization": basic("advisor", "right")}).status_code == 200
        assert seen == {"user": "advisor", "credential": kept}
        assert current_credential.get() == ""                                # nothing is left behind after the request


# ── Knox tokens ─────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def knox(monkeypatch, jwks_file):
    monkeypatch.setenv("CALLER_AUTH", "knox")
    monkeypatch.setenv("KNOX_JWKS_FILE", jwks_file)
    return Settings()


def test_a_token_is_checked_against_the_key_it_names(knox, mint, rsa_key):
    verifier = KnoxVerifier(knox)
    assert verifier.warm() == ["test-key"]
    other_name = jwt.encode({"sub": "advisor", "iss": "KNOXSSO", "exp": 4102444800}, rsa_key, algorithm="RS256", headers={"kid": "old-key"})
    with pytest.raises(AuthError, match="old-key"):
        verifier.verify(other_name)
    no_name = jwt.encode({"sub": "advisor", "iss": "KNOXSSO", "exp": 4102444800}, rsa_key, algorithm="RS256")
    assert verifier.verify(no_name) == "advisor"                              # one key in the set: that is the one
    for junk in ("", "abc", "a.b.c", "Bearer x"):
        with pytest.raises(AuthError):
            verifier.verify(junk)


def test_a_token_signed_with_a_shared_secret_made_from_the_public_key_is_refused(knox, jwks_file):
    public = json.loads(open(jwks_file).read())["keys"][0]
    enc = lambda data: __import__("base64").urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()
    import hashlib, hmac, base64
    head, body = enc({"alg": "HS256", "kid": "test-key"}), enc({"sub": "admin", "iss": "KNOXSSO", "exp": 4102444800})
    signature = base64.urlsafe_b64encode(hmac.new(json.dumps(public).encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    with pytest.raises(AuthError):
        KnoxVerifier(knox).verify(f"{head}.{body}.{signature}")


def test_a_replaced_key_file_is_read_again_without_a_restart(knox, jwks_file, mint):
    import os
    verifier = KnoxVerifier(knox)
    assert verifier.verify(mint()) == "advisor"
    new_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(new_key.public_key()))
    jwk.update({"kid": "test-key", "alg": "RS256", "use": "sig"})
    with open(jwks_file, "w") as out:
        json.dump({"keys": [jwk]}, out)
    os.utime(jwks_file, ns=(1, os.stat(jwks_file).st_mtime_ns + 1_000_000_000))
    assert verifier.verify(mint(key=new_key)) == "advisor"
    with pytest.raises(AuthError):
        verifier.verify(mint())                                               # the old key no longer signs


def test_a_clock_that_is_a_little_off_does_not_refuse_a_token_that_just_expired(knox, mint):
    import time
    assert KnoxVerifier(knox).verify(mint(exp=int(time.time()) - 10)) == "advisor"      # KNOX_LEEWAY_SECONDS defaults to 30
    with pytest.raises(AuthError):
        KnoxVerifier(knox).verify(mint(exp=int(time.time()) - 120))


def test_an_empty_audience_is_pointed_out_at_start_up(knox, monkeypatch):
    assert any("KNOX_AUDIENCE is empty" in note for note in knox.warnings())
    monkeypatch.setenv("KNOX_AUDIENCE", "cloudera-mcp")
    assert not any("KNOX_AUDIENCE" in note for note in Settings().warnings())


# ── addresses that answer without a credential, and the Host check ─────────────────────────────────
def test_ready_tells_whether_the_server_has_its_own_identity(monkeypatch):
    built, _ = serve(monkeypatch)
    with TestClient(built.app) as client:
        assert client.get("/readyz").json() == {"status": "ready"} and client.get("/healthz").status_code == 200

    from cloudera_mcp.auth.caller import AuthMiddleware

    def no_ticket():
        raise RuntimeError("kinit failed: keytab /etc/x.keytab not found")
    client = TestClient(AuthMiddleware(None, Settings(), built.authenticator, ready=no_ticket))
    answer = client.get("/readyz")
    assert answer.status_code == 503 and answer.json() == {"status": "not ready", "missing": "the server's own identity"}   # the reason stays in the log
    assert client.get("/healthz").status_code == 200                          # alive, though not ready


def test_only_http_gets_to_the_door(monkeypatch):
    from starlette.websockets import WebSocketDisconnect
    built, _ = serve(monkeypatch)
    with TestClient(built.app) as client:
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect("/mcp"):
                pass
        assert closed.value.code == 1008


def test_the_host_header_is_checked_only_when_hosts_are_named(monkeypatch):
    built, _ = serve(monkeypatch)
    with TestClient(built.app) as client:
        assert rpc(client, "tools/list", None, basic("advisor", "right")).status_code == 200      # "testserver": any host
    built, _ = serve(monkeypatch, MCP_ALLOWED_HOSTS="mcp.example.com:*, mcp.example.com")
    with TestClient(built.app) as client:
        assert rpc(client, "tools/list", None, basic("advisor", "right")).status_code == 421
        assert rpc(client, "tools/list", None, None).status_code == 401                            # sign-in still comes first
    built, _ = serve(monkeypatch, MCP_ALLOWED_HOSTS="mcp.example.com:*, mcp.example.com")
    with TestClient(built.app, base_url="https://mcp.example.com:8770") as client:
        assert rpc(client, "tools/list", None, basic("advisor", "right")).status_code == 200
