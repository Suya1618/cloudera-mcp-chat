import base64
import functools
import json
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from cloudera_mcp.tools.toolbox import Toolbox


def to_toml(document: dict) -> str:
    """A policy file's contents written as TOML, one `key = value` a line (tables and lists inline)."""
    def key(name: str) -> str:
        return name if name.replace("_", "").replace("-", "").isalnum() and name.isascii() else json.dumps(name, ensure_ascii=False)

    def value(item) -> str:
        if isinstance(item, bool):
            return "true" if item else "false"
        if isinstance(item, (int, float)):
            return repr(item)
        if isinstance(item, str):
            return json.dumps(item, ensure_ascii=False)   # a JSON string is a TOML basic string
        if isinstance(item, (list, tuple)):
            return "[" + ", ".join(value(part) for part in item) + "]"
        if isinstance(item, dict):
            return "{" + ", ".join(f"{key(name)} = {value(part)}" for name, part in item.items()) + "}"
        raise TypeError(f"TOML has no way to write {item!r}")

    return "".join(f"{key(name)} = {value(item)}\n" for name, item in document.items())

ENV_KEYS = ("CALLER_AUTH", "DEV_USER", "ALLOWED_USERS", "KNOX_JWKS_URL", "KNOX_JWKS_FILE", "KNOX_ISSUER",
            "KNOX_AUDIENCE", "LDAP_URL", "LDAP_USER_DN_PATTERN", "BACKEND_AUTH", "IMPERSONATE", "KRB_KEYTAB",
            "KRB_PRINCIPAL", "BACKEND_USER", "BACKEND_PASSWORD", "BACKEND_PASSWORD_FILE", "IMPALA_HOSTS",
            "RANGER_URL", "ATLAS_URL", "CA_BUNDLE", "MCP_TLS_CERT", "MCP_TLS_KEY", "MCP_HOST", "MCP_PUBLIC_URL",
            "KNOX_TOKEN_URL", "OAUTH_ISSUER", "OAUTH_JWKS_URL", "OAUTH_JWKS_FILE", "OAUTH_AUDIENCE", "OAUTH_SCOPES",
            "OAUTH_USER_CLAIM", "OAUTH_USER_DOMAINS", "OAUTH_USER_MAP_FILE", "OAUTH_LEEWAY_SECONDS",
            "SMALL_COUNT_USERS", "SMALL_COUNT_SCHEMA_FILE")


POLICY_KEYS = ("SEMANTIC_SEARCH_HIDDEN_INDICES", "RATE_LIMIT_PER_MINUTE", "AUTH_FAILURE_LIMIT", "AUTH_FAILURE_WINDOW_SECONDS", "MCP_ALLOWED_HOSTS", "MCP_ALLOWED_ORIGINS", "KNOX_LEEWAY_SECONDS", "IMPALA_QUERY_OPTIONS", "IMPALA_TIMEOUT_SECONDS", "IMPALA_DATABASE", "QUERY_MAX_CELL_CHARS", "QUERY_MAX_RESULT_CHARS", "AUDIT_LOG", "AUDIT_LOG_ARGUMENTS", "DISABLED_TOOLS", "SEMANTIC_SEARCH_URL", "SEMANTIC_SEARCH_TOKEN_URL", "SEMANTIC_SEARCH_MAX_HITS", "POLICY_FILE", "QUERY_NOT_IN_NULL_GUARD", "SMALL_COUNT_USERS", "SMALL_COUNT_MIN", "SMALL_COUNT_SCHEMA_FILE",
               "RESULT_DISPLAY_MASKS", "RESULT_MASKED_VALUE_PATTERNS", "OWN_CUSTOMER_USERS", "RESULT_COLUMN_MASKS",
               "RESULT_COLUMN_MASK_USERS")


@pytest.fixture(autouse=True)
def every_result_is_as_the_tool_says(monkeypatch):
    """Whatever a tool returns, in any test, is held against the fields the tool says it returns (`returns`, from
    which the tool reference is written). A field the reference does not have fails the test that produced it."""
    unsaid = []
    register = Toolbox.tool

    def tool(self, title, **said):
        decorate, returns = register(self, title, **said), said["returns"]

        def held(fn):
            @functools.wraps(fn)
            async def checked(**arguments):
                result = await fn(**arguments)
                if "*" not in returns and set(result) - set(returns):
                    unsaid.append(f"{fn.__name__}: {sorted(set(result) - set(returns))}")
                return result
            return decorate(checked)
        return held
    monkeypatch.setattr(Toolbox, "tool", tool)
    yield
    assert not unsaid, f"returned but not in the tool's `returns`: {unsaid}"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in ENV_KEYS + POLICY_KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(scope="session")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def jwks_file(tmp_path, rsa_key):
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(rsa_key.public_key()))
    jwk.update({"kid": "test-key", "alg": "RS256", "use": "sig"})
    path = tmp_path / "jwks.json"
    path.write_text(json.dumps({"keys": [jwk]}))
    return str(path)


@pytest.fixture
def mint(rsa_key):
    def _mint(key=None, **claims):
        import time
        payload = {"sub": "advisor", "iss": "KNOXSSO", "exp": int(time.time()) + 600}
        payload.update(claims)
        payload = {k: v for k, v in payload.items() if v is not None}
        return jwt.encode(payload, key or rsa_key, algorithm="RS256", headers={"kid": "test-key"})
    return _mint


def basic(user, password):
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


# What an MCP server built on the 1.x library answers to a request that names a protocol revision it does not know.
EARLIER_ONLY = {"jsonrpc": "2.0", "id": "server-error", "error": {"code": -32600, "message": (
    "Bad Request: Unsupported protocol version: 2026-07-28. Supported versions: 2024-11-05, 2025-03-26, 2025-06-18, 2025-11-25")}}


@pytest.fixture
def knox_server(monkeypatch, jwks_file):
    """This server answering on a socket of this machine, with stand-ins for the cluster: for the tests that drive it
    with a real MCP client. `got` lists, for each request to /mcp, the protocol revision its header names ("" for none).
    With `earlier_only` set, a request that names revision 2026-07-28 is answered the way an older server answers it."""
    from cloudera_mcp import server as server_module
    from cloudera_mcp.settings import Settings
    from sign_in_server import Served, listening_socket
    from test_server import FakeHttp, FakeImpala

    for name, value in {"CALLER_AUTH": "knox", "KNOX_JWKS_FILE": jwks_file, "BACKEND_AUTH": "basic", "BACKEND_USER": "svc",
                        "BACKEND_PASSWORD": "pw", "IMPALA_HOSTS": "impala.example", "RANGER_URL": "https://ranger.example:6182",
                        "ATLAS_URL": "https://atlas.example:31443"}.items():
        monkeypatch.setenv(name, value)
    impala = FakeImpala()
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: impala)
    monkeypatch.setattr(server_module, "ClusterHttp", lambda settings, kerberos: FakeHttp())
    app = server_module.build(Settings()).app
    sock, port = listening_socket()
    server = SimpleNamespace(url=f"http://127.0.0.1:{port}/mcp", impala=impala, got=[], earlier_only=False)

    async def watched(scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/mcp":
            revision = dict(scope["headers"]).get(b"mcp-protocol-version", b"").decode()
            server.got.append(revision)
            if server.earlier_only and revision == "2026-07-28":
                body = json.dumps(EARLIER_ONLY).encode()
                await send({"type": "http.response.start", "status": 400, "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": body})
                return
        await app(scope, receive, send)

    with Served(watched, sock):
        yield server
