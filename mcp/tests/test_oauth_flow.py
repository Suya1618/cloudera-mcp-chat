"""CALLER_AUTH=oauth from the outside, over real HTTP on this machine: the MCP SDK's own client is given nothing but
this server's address. From what the server tells it, it finds the sign-in server, registers, signs in and calls a tool.
The server, for its part, finds the sign-in server's keys from the issuer alone."""
import asyncio
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp import Client
from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider, TokenStorage
from mcp.shared.auth import OAuthClientMetadata

from cloudera_mcp import server as server_module
from cloudera_mcp.settings import Settings

from sign_in_server import Served, SignInServer, listening_socket
from test_server import HEADERS, FakeHttp, FakeImpala

REDIRECT = "http://localhost:3030/callback"


class Remembered(TokenStorage):
    """What a client keeps between calls: its registration and its tokens."""

    def __init__(self):
        self.tokens = self.client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client_info):
        self.client = client_info


@pytest.fixture
def served(monkeypatch):
    sign_in_socket, sign_in_port = listening_socket()
    mcp_socket, mcp_port = listening_socket()
    sign_in = SignInServer(f"http://127.0.0.1:{sign_in_port}", ["cloudera-mcp"])
    for name, value in {"CALLER_AUTH": "oauth", "MCP_PUBLIC_URL": f"http://127.0.0.1:{mcp_port}", "OAUTH_ISSUER": sign_in.issuer,
                        "OAUTH_SCOPES": "cloudera-mcp", "OAUTH_USER_DOMAINS": "example.com", "BACKEND_AUTH": "basic",
                        "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw", "IMPALA_HOSTS": "impala.example",
                        "RANGER_URL": "https://ranger.example:6182", "ATLAS_URL": "https://atlas.example:31443"}.items():
        monkeypatch.setenv(name, value)
    impala = FakeImpala()
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: impala)
    monkeypatch.setattr(server_module, "ClusterHttp", lambda settings, kerberos: FakeHttp())
    settings = Settings()
    assert settings.check() == []
    with Served(sign_in.app(), sign_in_socket), Served(server_module.build(settings).app, mcp_socket):
        yield settings, sign_in, impala


def sign_in_and_call(address: str, storage: Remembered, tool: str, arguments: dict):
    """What a client does with an address and nothing else. The browser's part, following the sign-in address to where
    it sends the person back, is played here: the test sign-in server asks nobody anything."""
    sent_back = {}

    async def open_in_browser(sign_in_address: str) -> None:
        async with httpx2.AsyncClient() as browser:
            answer = await browser.get(sign_in_address, follow_redirects=False)
        assert answer.status_code == 302, answer.text
        sent_back.update(parse_qs(urlsplit(answer.headers["location"]).query))

    async def came_back() -> AuthorizationCodeResult:
        return AuthorizationCodeResult(code=sent_back["code"][0], state=sent_back.get("state", [None])[0])

    async def run():
        client = OAuthClientMetadata(client_name="test client", redirect_uris=[REDIRECT], grant_types=["authorization_code", "refresh_token"],
                                     response_types=["code"], token_endpoint_auth_method="none")
        provider = OAuthClientProvider(address, client, storage, redirect_handler=open_in_browser, callback_handler=came_back)
        async with Client(address, auth=provider) as client:
            return client.protocol_version, await client.call_tool(tool, arguments)

    return asyncio.run(run())


def test_a_client_that_knows_only_the_address_signs_in_and_calls_a_tool(served):
    settings, sign_in, impala = served
    address = settings.resource_url
    assert httpx2.post(address, headers=HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401

    storage = Remembered()
    spoken, result = sign_in_and_call(address, storage, "impala_list_tables", {"database": "sales"})
    assert not result.is_error
    assert spoken == "2026-07-28"                                             # the newest revision, with no handshake
    assert impala.calls[-1][0] == "advisor"                                   # advisor@example.com at the sign-in server
    # what the client asked the sign-in server for: a token for this server and no other, with the scope it was told of
    assert sign_in.asked == [{"resource": address, "scopes": ["cloudera-mcp"], "pkce": True}]
    assert storage.client is not None and storage.tokens.access_token         # it registered itself, and holds a token

    sign_in.signs_in = {"sub": "77aa-opaque-id", "preferred_username": "analyst@example.com"}   # another person, another client
    sign_in_and_call(address, Remembered(), "impala_list_tables", {"database": "sales"})
    assert impala.calls[-1][0] == "analyst"


def test_the_same_sign_in_servers_token_for_another_service_is_refused(served):
    settings, sign_in, impala = served
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "whoami", "arguments": {}}}

    def status(token):
        return httpx2.post(settings.resource_url, headers={**HEADERS, "Authorization": f"Bearer {token}"}, json=request).status_code

    assert status(sign_in.token(aud=settings.resource_url)) == 200            # the keys were found from the issuer alone
    assert status(sign_in.token(aud="http://127.0.0.1:1/mcp")) == 401         # a real token of a real user, for somebody else
    assert status(sign_in.token()) == 401                                     # for nobody in particular
    assert status(sign_in.token(aud=settings.resource_url, preferred_username="advisor@partner.example.net")) == 401
