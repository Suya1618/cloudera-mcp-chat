import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from cloudera_mcp.settings import Settings
from cloudera_mcp.auth.caller import Authenticator
from cloudera_mcp.auth.knox import KnoxVerifier
from cloudera_mcp.auth.ldap import LdapAuthenticator
from cloudera_mcp.errors import AuthError

from conftest import basic


@pytest.fixture
def knox_settings(monkeypatch, jwks_file):
    monkeypatch.setenv("CALLER_AUTH", "knox,ldap")
    monkeypatch.setenv("KNOX_JWKS_FILE", jwks_file)
    monkeypatch.setenv("LDAP_URL", "ldaps://ipa:636")
    monkeypatch.setenv("LDAP_USER_DN_PATTERN", "uid={user},cn=users,dc=x")
    return Settings()


def test_knox_accepts_valid_token(knox_settings, mint):
    assert KnoxVerifier(knox_settings).verify(mint()) == "advisor"


@pytest.mark.parametrize("claims", [{"exp": 1}, {"iss": "someone-else"}, {"sub": None}])
def test_knox_rejects_bad_claims(knox_settings, mint, claims):
    with pytest.raises(AuthError):
        KnoxVerifier(knox_settings).verify(mint(**claims))


def test_knox_rejects_token_signed_by_another_key(knox_settings, mint):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(AuthError):
        KnoxVerifier(knox_settings).verify(mint(key=other))


def test_knox_rejects_unsigned_token(knox_settings):
    import base64, json, time
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    token = enc({"alg": "none", "kid": "test-key"}) + "." + enc({"sub": "admin", "iss": "KNOXSSO", "exp": time.time() + 60}) + "."
    with pytest.raises(AuthError):
        KnoxVerifier(knox_settings).verify(token)


def test_knox_audience_enforced_when_configured(knox_settings, mint):
    knox_settings.knox_audience = "cloudera-mcp"
    verifier = KnoxVerifier(knox_settings)
    assert verifier.verify(mint(aud="cloudera-mcp")) == "advisor"
    with pytest.raises(AuthError):
        verifier.verify(mint())


class FakeLdap(LdapAuthenticator):
    def __init__(self, settings, passwords):
        super().__init__(settings)
        self.passwords, self.binds = passwords, 0

    def _bind(self, user, password):
        self.binds += 1
        if self.passwords.get(user) != password:
            raise AuthError("bind failed")


def test_ldap_bind_and_cache(knox_settings):
    ldap = FakeLdap(knox_settings, {"advisor": "pw"})
    assert ldap.verify("advisor", "pw") == "advisor"
    assert ldap.verify("advisor", "pw") == "advisor"
    assert ldap.binds == 1  # second call served from the cache
    with pytest.raises(AuthError):
        ldap.verify("advisor", "wrong")  # a wrong password never hits the cache
    assert ldap.binds == 2


@pytest.mark.parametrize("user,password", [("advisor", ""), ("a,cn=admin", "pw"), ("*", "pw"), ("", "pw")])
def test_ldap_rejects_empty_password_and_dn_injection(knox_settings, user, password):
    ldap = FakeLdap(knox_settings, {user: password})
    with pytest.raises(AuthError):
        ldap.verify(user, password)
    assert ldap.binds == 0


def test_authenticator_routes_by_scheme(knox_settings, mint):
    auth = Authenticator(knox_settings, ldap=FakeLdap(knox_settings, {"admin_user": "pw"}))
    assert auth.authenticate("Bearer " + mint()) == ("advisor", "knox")
    assert auth.authenticate(basic("admin_user", "pw")) == ("admin_user", "ldap")
    for header in ("", "Bearer", "Basic !!!", "Negotiate abc", basic("admin_user", "bad")):
        with pytest.raises(AuthError):
            auth.authenticate(header)


def test_disabled_mode_is_not_accepted(monkeypatch, jwks_file, mint):
    monkeypatch.setenv("CALLER_AUTH", "knox")
    monkeypatch.setenv("KNOX_JWKS_FILE", jwks_file)
    auth = Authenticator(Settings())
    assert auth.authenticate("Bearer " + mint())[0] == "advisor"
    with pytest.raises(AuthError):
        auth.authenticate(basic("advisor", "pw"))
