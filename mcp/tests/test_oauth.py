"""CALLER_AUTH=oauth: a token of a standard sign-in server is accepted only when that server signed it, for this server,
and the person it names becomes the cluster's name for them. And what a client is told about where to sign in."""
import base64
import hashlib
import hmac
import json
import os
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from starlette.testclient import TestClient

from cloudera_mcp import server as server_module
from cloudera_mcp.auth.caller import AuthMiddleware, Authenticator
from cloudera_mcp.auth.context import current_credential, current_user
from cloudera_mcp.auth.oauth import OAuthVerifier, UserNames, find_keys_address, metadata_addresses
from cloudera_mcp.errors import AuthError, AuthUnavailable
from cloudera_mcp.settings import Settings

from test_server import FakeHttp, FakeImpala, call, rpc

ISSUER = "https://login.example.com/realms/corp"
PUBLIC = "https://mcp.example.com"
RESOURCE = PUBLIC + "/mcp"


@pytest.fixture
def oauth(monkeypatch, jwks_file):
    for name, value in {"CALLER_AUTH": "oauth", "MCP_PUBLIC_URL": PUBLIC, "OAUTH_ISSUER": ISSUER, "OAUTH_JWKS_FILE": jwks_file,
                        "BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw", "IMPALA_HOSTS": "impala.example",
                        "RANGER_URL": "https://ranger.example:6182", "ATLAS_URL": "https://atlas.example:31443"}.items():
        monkeypatch.setenv(name, value)
    return Settings()


@pytest.fixture
def token(mint):
    """A token as the sign-in server issues it for this server; a claim given as None is left out."""
    def _token(**claims):
        return mint(**{"iss": ISSUER, "aud": RESOURCE, "sub": "f3a1-opaque", "preferred_username": "advisor", **claims})
    return _token


# ── the token ───────────────────────────────────────────────────────────────────────────────
def test_a_token_the_sign_in_server_issued_for_this_server_is_accepted(oauth, token):
    assert oauth.check() == []
    verifier = OAuthVerifier(oauth)
    assert verifier.warm() == ["test-key"]
    assert verifier.verify(token()) == "advisor"
    assert verifier.verify(token(aud=["https://other.example.com", RESOURCE])) == "advisor"   # one of several audiences


@pytest.mark.parametrize("claims", [
    {"aud": "https://other.example.com/mcp"},   # issued for another service: not ours to accept, whoever the user is
    {"aud": None},                              # issued for nobody in particular
    {"aud": PUBLIC},                            # the host alone is not this server's address
    {"iss": "https://login.example.com/realms/other"},
    {"iss": ISSUER + "/"},                      # the issuer is compared exactly
    {"iss": None},
    {"exp": 1},
    {"exp": None},
    {"preferred_username": None},               # nobody to run as
    {"preferred_username": ""},
    {"preferred_username": 7},
])
def test_a_token_that_is_not_for_this_server_or_names_nobody_is_refused(oauth, token, claims):
    with pytest.raises(AuthError):
        OAuthVerifier(oauth).verify(token(**claims))


def test_a_token_signed_by_anybody_else_is_refused(oauth, token, jwks_file):
    verifier = OAuthVerifier(oauth)
    with pytest.raises(AuthError):
        verifier.verify(token(key=rsa.generate_private_key(public_exponent=65537, key_size=2048)))
    enc = lambda data: base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()
    body = enc({"iss": ISSUER, "aud": RESOURCE, "preferred_username": "admin", "exp": 4102444800})
    with pytest.raises(AuthError):                                            # no signature at all
        verifier.verify(enc({"alg": "none", "kid": "test-key"}) + "." + body + ".")
    public = json.loads(open(jwks_file).read())["keys"][0]                    # the public key passed off as a shared secret
    head = enc({"alg": "HS256", "kid": "test-key"})
    signature = base64.urlsafe_b64encode(hmac.new(json.dumps(public).encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    with pytest.raises(AuthError):
        verifier.verify(f"{head}.{body}.{signature.rstrip(b'=').decode()}")
    for junk in ("", "abc", "a.b.c"):
        with pytest.raises(AuthError):
            verifier.verify(junk)


def test_the_audience_is_this_servers_address_unless_another_is_set(oauth, token, monkeypatch):
    assert oauth.oauth_audiences == [RESOURCE]
    monkeypatch.setenv("OAUTH_AUDIENCE", "api://cloudera-mcp, 6f0c-app-id")
    verifier = OAuthVerifier(Settings())
    assert verifier.verify(token(aud="api://cloudera-mcp")) == "advisor"
    assert verifier.verify(token(aud="6f0c-app-id")) == "advisor"
    with pytest.raises(AuthError):
        verifier.verify(token())                                              # the address no longer counts once another is set


def test_a_sign_in_server_that_signs_with_an_elliptic_curve_key_is_accepted(oauth, tmp_path, monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": "ec-key", "use": "sig"})
    path = tmp_path / "ec-jwks.json"
    path.write_text(json.dumps({"keys": [jwk]}))
    monkeypatch.setenv("OAUTH_JWKS_FILE", str(path))
    claims = {"iss": ISSUER, "aud": RESOURCE, "preferred_username": "advisor", "exp": int(time.time()) + 600}
    assert OAuthVerifier(Settings()).verify(jwt.encode(claims, key, algorithm="ES256", headers={"kid": "ec-key"})) == "advisor"


def test_a_clock_that_is_a_little_off_does_not_refuse_a_token_that_just_expired(oauth, token):
    assert OAuthVerifier(oauth).verify(token(exp=int(time.time()) - 10)) == "advisor"   # OAUTH_LEEWAY_SECONDS defaults to 30
    with pytest.raises(AuthError):
        OAuthVerifier(oauth).verify(token(exp=int(time.time()) - 120))


# ── who the token names ─────────────────────────────────────────────────────────────────────
def test_an_address_becomes_a_user_name_only_in_a_domain_that_was_listed(oauth, token, monkeypatch):
    with pytest.raises(AuthError, match="OAUTH_USER_DOMAINS"):                # nobody listed the domain: nobody is guessed at
        OAuthVerifier(oauth).verify(token(preferred_username="advisor@example.com"))
    monkeypatch.setenv("OAUTH_USER_DOMAINS", "example.com")
    verifier = OAuthVerifier(Settings())
    assert verifier.verify(token(preferred_username="Advisor@Example.COM")) == "advisor"
    assert verifier.verify(token(preferred_username="advisor")) == "advisor"  # a plain name is used as it is
    for other in ("advisor@partner.example.net", "advisor@evil.example.com", "advisor@example.com@partner.example.net",
                  "a b@example.com", "@example.com", "../etc@example.com"):
        with pytest.raises(AuthError):
            verifier.verify(token(preferred_username=other))


def test_another_claim_can_name_the_user(oauth, token, monkeypatch):
    monkeypatch.setenv("OAUTH_USER_CLAIM", "upn")
    monkeypatch.setenv("OAUTH_USER_DOMAINS", "example.com")
    verifier = OAuthVerifier(Settings())
    assert verifier.verify(token(upn="analyst@example.com")) == "analyst"     # not the preferred_username beside it
    with pytest.raises(AuthError, match="upn"):
        verifier.verify(token())


def test_a_table_names_the_people_whose_cluster_name_cannot_be_worked_out(oauth, token, tmp_path, monkeypatch):
    table = tmp_path / "oauth-users.toml"
    table.write_text('[users]\n"Kim.Minsu@example.com" = "mskim"\n"0b7e-opaque-id" = "analyst"\n')
    monkeypatch.setenv("OAUTH_USER_MAP_FILE", str(table))
    monkeypatch.setenv("OAUTH_USER_DOMAINS", "example.com")
    settings = Settings()
    assert settings.check() == []
    verifier = OAuthVerifier(settings)
    assert verifier.verify(token(preferred_username="kim.minsu@example.com")) == "mskim"   # the table comes first
    assert verifier.verify(token(preferred_username="0b7e-opaque-id")) == "analyst"
    assert verifier.verify(token(preferred_username="advisor@example.com")) == "advisor"   # not in it: the domain rule
    table.write_text('[users]\n"kim.minsu@example.com" = "minsu"\n')          # replaced: read again without a restart
    os.utime(table, ns=(1, table.stat().st_mtime_ns + 1_000_000_000))
    assert verifier.verify(token(preferred_username="kim.minsu@example.com")) == "minsu"
    table.write_text("not a table")                                            # nobody is let in under a table that cannot be read
    os.utime(table, ns=(1, table.stat().st_mtime_ns + 1_000_000_000))
    with pytest.raises(AuthUnavailable):
        verifier.verify(token(preferred_username="advisor"))


@pytest.mark.parametrize("text,problem", [("[users]\n\"kim@example.com\" = \"not a name\"\n", "not a cluster user name"),
                                          ("[people]\nkim = \"kim\"\n", "one table"), ("users = 3\n", "one table"),
                                          ("[users\n", "cannot be read")])
def test_a_table_that_is_written_wrong_stops_the_server_from_starting(oauth, tmp_path, monkeypatch, text, problem):
    table = tmp_path / "oauth-users.toml"
    table.write_text(text)
    monkeypatch.setenv("OAUTH_USER_MAP_FILE", str(table))
    assert any(problem in found for found in Settings().check())


def test_user_names_say_which_setting_would_let_a_refused_person_in(oauth):
    with pytest.raises(AuthError, match="OAUTH_USER_MAP_FILE"):
        UserNames(oauth).of({"preferred_username": "kim@example.com"})


# ── finding the sign-in server's keys ───────────────────────────────────────────────────────
def test_where_an_issuer_publishes_what_it_is():
    assert metadata_addresses("https://login.example.com") == [
        "https://login.example.com/.well-known/oauth-authorization-server",
        "https://login.example.com/.well-known/openid-configuration"]
    assert metadata_addresses("https://login.example.com/") == metadata_addresses("https://login.example.com")
    assert metadata_addresses("https://login.example.com/tenant-1/v2.0") == [
        "https://login.example.com/.well-known/oauth-authorization-server/tenant-1/v2.0",
        "https://login.example.com/.well-known/openid-configuration/tenant-1/v2.0",
        "https://login.example.com/tenant-1/v2.0/.well-known/openid-configuration"]


def test_the_keys_are_found_from_the_issuer(monkeypatch):
    asked = []

    def fetch(address):
        asked.append(address)
        if address.endswith("/realms/corp/.well-known/openid-configuration"):
            return {"issuer": ISSUER, "jwks_uri": "https://login.example.com/realms/corp/certs"}
        raise ValueError("HTTP 404")

    assert find_keys_address(ISSUER, fetch) == "https://login.example.com/realms/corp/certs"
    assert len(asked) == 3                                                    # the two addresses before it did not answer
    with pytest.raises(AuthUnavailable, match="OAUTH_JWKS_URL"):
        find_keys_address("https://nowhere.example.com", fetch)
    with pytest.raises(AuthUnavailable, match="exactly"):                     # a document that speaks for another issuer
        find_keys_address(ISSUER, lambda address: {"issuer": ISSUER + "/", "jwks_uri": "https://login.example.com/certs"})
    with pytest.raises(AuthUnavailable, match="not https"):
        find_keys_address(ISSUER, lambda address: {"issuer": ISSUER, "jwks_uri": "http://login.example.com/certs"})
    with pytest.raises(AuthUnavailable):
        find_keys_address(ISSUER, lambda address: ["not", "a", "document"])


def test_a_sign_in_server_that_cannot_be_found_is_not_asked_on_every_request(monkeypatch, token):
    for name, value in {"CALLER_AUTH": "oauth", "MCP_PUBLIC_URL": PUBLIC, "OAUTH_ISSUER": ISSUER}.items():
        monkeypatch.setenv(name, value)
    asked = []

    def fetch(address):
        asked.append(address)
        raise ValueError("connection refused")

    verifier = OAuthVerifier(Settings(), fetch=fetch)
    for _ in range(3):
        with pytest.raises(AuthUnavailable):                                  # says nothing about the token: it was not checked
            verifier.verify(token())
    assert len(asked) == 3                                                    # one round of three addresses, not three rounds
    monkeypatch.setattr("cloudera_mcp.auth.oauth.DISCOVERY_RETRY_SECONDS", 0)
    with pytest.raises(AuthUnavailable):
        verifier.verify(token())
    assert len(asked) == 6                                                    # asked again once the wait is over


# ── settings ────────────────────────────────────────────────────────────────────────────────
def test_the_server_does_not_start_without_what_oauth_needs(monkeypatch, oauth):
    for name in ("MCP_PUBLIC_URL", "OAUTH_ISSUER", "OAUTH_JWKS_FILE"):
        monkeypatch.delenv(name)
    problems = Settings().check()
    assert any("OAUTH_ISSUER" in found for found in problems) and any("MCP_PUBLIC_URL" in found for found in problems)
    monkeypatch.setenv("MCP_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("OAUTH_ISSUER", "http://login.example.com")           # tokens are only as good as the way their keys arrive
    assert Settings().check() == ["OAUTH_ISSUER must be an https address"]
    monkeypatch.setenv("OAUTH_ISSUER", "http://127.0.0.1:9000")              # a sign-in server on this machine, while developing
    assert Settings().check() == []
    monkeypatch.setenv("OAUTH_ISSUER", ISSUER)
    monkeypatch.setenv("OAUTH_JWKS_URL", "http://login.example.com/certs")
    assert Settings().check() == ["OAUTH_JWKS_URL must be an https address"]
    monkeypatch.setenv("OAUTH_JWKS_URL", "")
    monkeypatch.setenv("OAUTH_JWKS_FILE", "/nowhere/jwks.json")
    assert Settings().check() == ["OAUTH_JWKS_FILE not found: /nowhere/jwks.json"]


def test_semantic_search_needs_a_sign_in_that_knox_takes(oauth, monkeypatch):
    monkeypatch.setenv("SEMANTIC_SEARCH_URL", "https://knox.example:8443/gateway/cdp-proxy-api/opensearch")
    assert any("CALLER_AUTH=oauth is not handed on" in found for found in Settings().check())   # oauth alone: nothing to hand to Knox
    monkeypatch.setenv("CALLER_AUTH", "oauth,ldap")
    monkeypatch.setenv("LDAP_URL", "ldaps://ipa:636")
    monkeypatch.setenv("LDAP_USER_DN_PATTERN", "uid={user},cn=users,dc=x")
    settings = Settings()
    assert settings.check() == []
    assert any("Semantic Search is not open to callers who sign in with OAUTH_ISSUER" in note for note in settings.warnings())


# ── at the door ─────────────────────────────────────────────────────────────────────────────
def test_with_knox_and_oauth_both_on_a_token_goes_to_whoever_it_says_issued_it(oauth, token, mint, monkeypatch, jwks_file):
    monkeypatch.setenv("CALLER_AUTH", "knox,oauth")
    monkeypatch.setenv("KNOX_JWKS_FILE", jwks_file)
    auth = Authenticator(Settings())
    assert auth.authenticate("Bearer " + mint(sub="analyst")) == ("analyst", "knox")
    assert auth.authenticate("Bearer " + token()) == ("advisor", "oauth")
    with pytest.raises(AuthError):                                            # says the sign-in server issued it, for somebody else:
        auth.authenticate("Bearer " + token(aud="https://other.example.com/mcp"))   # refused there, and not tried as a Knox token
    with pytest.raises(AuthError):
        auth.authenticate("Bearer " + mint(iss="somebody-else"))
    with pytest.raises(AuthError):
        auth.authenticate("Bearer not-a-token")


def test_a_knox_token_is_not_accepted_where_only_oauth_is_on(oauth, mint, token):
    auth = Authenticator(oauth)
    assert auth.authenticate("Bearer " + token()) == ("advisor", "oauth")
    with pytest.raises(AuthError):
        auth.authenticate("Bearer " + mint())


@pytest.fixture
def app(monkeypatch, oauth):
    monkeypatch.setenv("OAUTH_USER_DOMAINS", "example.com")
    monkeypatch.setenv("OAUTH_SCOPES", "openid, cloudera-mcp")
    impala = FakeImpala()
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: impala)
    monkeypatch.setattr(server_module, "ClusterHttp", lambda settings, kerberos: FakeHttp())
    settings = Settings()
    assert settings.check() == []
    with TestClient(server_module.build(settings).app) as client:
        client.impala = impala
        yield client


def test_a_client_is_told_where_to_sign_in(app):
    answer = rpc(app, "tools/list")
    assert answer.status_code == 401
    assert answer.headers.get_list("www-authenticate") == [
        f'Bearer resource_metadata="{PUBLIC}/.well-known/oauth-protected-resource/mcp", scope="openid cloudera-mcp"']
    for address in ("/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource"):
        document = app.get(address)                                           # answers without a credential
        assert document.status_code == 200
        assert document.json() == {"resource": RESOURCE, "authorization_servers": [ISSUER], "bearer_methods_supported": ["header"],
                                   "scopes_supported": ["openid", "cloudera-mcp"]}


def test_knox_is_not_given_out_as_a_sign_in_server(monkeypatch, jwks_file):
    for name, value in {"CALLER_AUTH": "knox", "KNOX_JWKS_FILE": jwks_file, "MCP_PUBLIC_URL": PUBLIC,
                        "KNOX_TOKEN_URL": "https://knox.example:8443/gateway/homepage/knoxtoken/api/v1/token"}.items():
        monkeypatch.setenv(name, value)
    settings = Settings()
    client = TestClient(AuthMiddleware(None, settings, Authenticator(settings)))
    document = client.get("/.well-known/oauth-protected-resource").json()
    assert document["authorization_servers"] == [] and "scopes_supported" not in document
    assert document["knox_token_url"] == settings.knox_token_url              # where a Knox token is had, said apart
    challenge = client.post("/mcp").headers["www-authenticate"]
    assert challenge == f'Bearer resource_metadata="{PUBLIC}/.well-known/oauth-protected-resource/mcp"'


def test_a_signed_in_caller_runs_as_the_cluster_user(app, token):
    _, who = call(app, "whoami", auth="Bearer " + token(preferred_username="Advisor@example.com"))
    assert who["user"] == "advisor"
    call(app, "impala_list_tables", {"database": "sales"}, auth="Bearer " + token(preferred_username="analyst@example.com"))
    assert app.impala.calls[-1][0] == "analyst"                               # the statement ran as that person
    for refused in (token(aud="https://other.example.com/mcp"), token(exp=1), token(preferred_username="advisor@partner.example.net")):
        assert rpc(app, "tools/call", {"name": "whoami", "arguments": {}}, "Bearer " + refused).status_code == 401
    assert len(app.impala.calls) == 1


def test_the_allow_list_applies_to_the_cluster_name(app, token, monkeypatch):
    monkeypatch.setattr(app.app.settings, "allowed_users", ["advisor"])
    assert rpc(app, "tools/list", auth="Bearer " + token(preferred_username="advisor@example.com")).status_code == 200
    assert rpc(app, "tools/list", auth="Bearer " + token(preferred_username="analyst@example.com")).status_code == 403


def test_the_token_is_not_kept_for_semantic_search(monkeypatch, oauth, token, jwks_file):
    seen = {}

    async def tool_side(scope, receive, send):
        seen.update(user=current_user.get(), credential=current_credential.get())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    for name, value in {"CALLER_AUTH": "knox,oauth", "KNOX_JWKS_FILE": jwks_file,
                        "SEMANTIC_SEARCH_TOKEN_URL": "https://knox.example:8443/gateway/cdp-proxy-token/opensearch"}.items():
        monkeypatch.setenv(name, value)
    settings = Settings()
    assert settings.check() == []
    client = TestClient(AuthMiddleware(tool_side, settings, Authenticator(settings)))
    assert client.post("/mcp", headers={"Authorization": "Bearer " + token()}).status_code == 200
    assert seen == {"user": "advisor", "credential": ""}                      # issued for this server: it goes nowhere else
