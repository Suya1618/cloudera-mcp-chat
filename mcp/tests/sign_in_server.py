"""A sign-in server for the tests: OAuth 2.1 with a published description of itself, client registration, the
authorization-code flow with PKCE, and signed tokens. Built from the MCP SDK's own parts, so that the server under test
meets a sign-in server it did not write. It signs in whoever `signs_in` says, without asking: there is no screen.

Not for any other use: it keeps everything in memory and its keys are made when it starts.
"""
import json
import secrets
import socket
import threading
import time

import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp.server.auth.provider import AuthorizationCode, construct_redirect_uri
from mcp.server.auth.routes import build_metadata, create_auth_routes
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthToken
from pydantic import AnyHttpUrl
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

KEY_ID = "sign-in-key"


class SignInServer:
    def __init__(self, issuer: str, scopes: list[str]):
        self.issuer, self.scopes = issuer, scopes
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.signs_in = {"sub": "0b7e-opaque-id", "preferred_username": "advisor@example.com"}
        self.clients, self.codes, self.asked = {}, {}, []

    # ── what the SDK's routes ask of a sign-in server ──
    async def get_client(self, client_id):
        return self.clients.get(client_id)

    async def register_client(self, client_info):
        self.clients[client_info.client_id] = client_info

    async def authorize(self, client, params):
        """The person has signed in and agreed: back to the client with a code."""
        code = secrets.token_urlsafe(24)
        self.codes[code] = AuthorizationCode(
            code=code, scopes=params.scopes or self.scopes, expires_at=time.time() + 60, client_id=client.client_id,
            code_challenge=params.code_challenge, redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly, resource=params.resource)
        self.asked.append({"resource": params.resource, "scopes": params.scopes, "pkce": bool(params.code_challenge)})
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(self, client, authorization_code):
        return self.codes.get(authorization_code)

    async def exchange_authorization_code(self, client, authorization_code):
        del self.codes[authorization_code.code]   # a code is good once
        token = self.token(aud=authorization_code.resource, scope=" ".join(authorization_code.scopes))
        return OAuthToken(access_token=token, token_type="Bearer", expires_in=600, scope=" ".join(authorization_code.scopes))

    async def load_refresh_token(self, client, refresh_token):
        return None

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        raise NotImplementedError

    async def load_access_token(self, token):
        return None

    async def revoke_token(self, token):
        return None

    # ── its tokens and keys ──
    def token(self, **claims) -> str:
        payload = {"iss": self.issuer, "exp": int(time.time()) + 600, **self.signs_in, **claims}
        return jwt.encode(payload, self.key, algorithm="RS256", headers={"kid": KEY_ID})

    def keys(self) -> dict:
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {"keys": [{**jwk, "kid": KEY_ID, "alg": "RS256", "use": "sig"}]}

    def app(self) -> Starlette:
        registration = ClientRegistrationOptions(enabled=True, valid_scopes=self.scopes, default_scopes=self.scopes)
        document = build_metadata(AnyHttpUrl(self.issuer), None, registration, RevocationOptions()).model_dump(mode="json", exclude_none=True)
        # written as the tokens write it (the SDK's model adds a slash to a bare host), and with where the keys are
        document.update(issuer=self.issuer, jwks_uri=f"{self.issuer}/jwks.json")

        async def metadata(request):
            return JSONResponse(document)

        async def keys(request):
            return JSONResponse(self.keys())

        return Starlette(routes=[Route("/.well-known/oauth-authorization-server", metadata), Route("/jwks.json", keys),
                                 *create_auth_routes(self, AnyHttpUrl(self.issuer), client_registration_options=registration)])


def listening_socket() -> tuple[socket.socket, int]:
    """A socket already bound to a free port of this machine, so that a server knows its address before it starts."""
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    return sock, sock.getsockname()[1]


class Served:
    """An ASGI app answering on a socket, in a thread of its own, for as long as the `with` block lasts."""

    def __init__(self, app, sock):
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="on", access_log=False))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [sock]}, daemon=True)

    def __enter__(self):
        self.thread.start()
        waited = time.monotonic()
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() - waited > 10:
                raise RuntimeError("the server did not start")
            time.sleep(0.01)
        return self

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(timeout=10)
