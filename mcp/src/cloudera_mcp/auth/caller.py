"""Who is calling.

Three interchangeable ways for a caller to prove identity, enabled with CALLER_AUTH:

  knox   Authorization: Bearer <Knox JWT>. Verified offline against Knox's JWKS; `sub` is the user (knox.py).
  ldap   Authorization: Basic <user:password>. Verified by binding to LDAP as that user (ldap.py).
  oauth  Authorization: Bearer <JWT of a standard sign-in server>. Verified offline against that server's keys, and
         only when issued for this server (oauth.py). A client finds the sign-in server from the metadata below.

Verification is fail-closed: a request without a valid credential gets 401 before any tool runs. What a request that
got in carries to the tools is in context.py.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging

import anyio

from ..errors import AuthError, AuthThrottled
from .context import SESSION_RE, USERNAME_RE, acting_as
from .knox import KnoxVerifier
from .ldap import LdapAuthenticator
from .oauth import OAuthVerifier

log = logging.getLogger("cloudera_mcp.auth")


class Authenticator:
    """Turn an Authorization header into a user name according to the enabled modes."""

    def __init__(self, settings, knox: KnoxVerifier | None = None, ldap: LdapAuthenticator | None = None,
                 oauth: OAuthVerifier | None = None):
        self.settings = settings
        self.modes = set(settings.caller_auth)
        self.knox = knox or (KnoxVerifier(settings) if "knox" in self.modes else None)
        self.ldap = ldap or (LdapAuthenticator(settings) if "ldap" in self.modes else None)
        self.oauth = oauth or (OAuthVerifier(settings) if "oauth" in self.modes else None)

    def challenges(self) -> list[str]:
        out = []
        if self.knox or self.oauth:
            # where the metadata is: the well-known part goes between the host and this server's path (RFC 9728)
            meta = f'{self.settings.public_url}/.well-known/oauth-protected-resource/mcp' if self.settings.public_url else ""
            scopes = " ".join(self.settings.oauth_scopes) if self.oauth else ""
            out.append(", ".join(part for part in (f'Bearer resource_metadata="{meta}"' if meta else "Bearer",
                                                   f'scope="{scopes}"' if meta and scopes else "") if part))
        if self.ldap:
            out.append('Basic realm="cloudera-mcp", charset="UTF-8"')
        return out

    def authenticate(self, header: str) -> tuple[str, str]:
        """Return (user, method) or raise AuthError."""
        if "none" in self.modes:
            return self.settings.dev_user, "none"
        scheme, _, value = header.partition(" ")
        scheme, value = scheme.lower(), value.strip()
        if scheme == "bearer" and self.oauth and value and (self.knox is None or self.oauth.issued(value)):
            return self.oauth.verify(value), "oauth"   # with both kinds of token on, a token goes to whoever it says issued it
        if scheme == "bearer" and self.knox and value:
            user = self.knox.verify(value)
            if not USERNAME_RE.match(user):
                raise AuthError("token subject is not a valid user name")
            return user, "knox"
        if scheme == "basic" and self.ldap and value:
            try:
                decoded = base64.b64decode(value, validate=True).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError) as exc:
                raise AuthError("malformed Basic credentials") from exc
            user, sep, password = decoded.partition(":")
            if not sep:
                raise AuthError("malformed Basic credentials")
            return self.ldap.verify(user, password), "ldap"
        raise AuthError("missing or unsupported credentials")


class AuthMiddleware:
    """The front door: an ASGI layer that lets a request through to the MCP endpoint only with a credential that
    checks out. Three addresses answer without one: /healthz (the process is up), /readyz (it can reach for its own
    identity), and the metadata that tells an MCP client where to get a token."""

    def __init__(self, app, settings, authenticator: Authenticator, health=None, audit=None, ready=None):
        self.app = app
        self.settings = settings
        self.authenticator = authenticator
        self.audit = audit
        self.health = health or (lambda: {"status": "ok"})
        self.ready = ready or (lambda: "")   # empty when ready, else what is missing
        # the metadata answers at both addresses a client may try: the plain one, and the one that ends in this server's path
        self.open = {"/healthz": self._health, "/readyz": self._ready, "/.well-known/oauth-protected-resource": self._metadata,
                     "/.well-known/oauth-protected-resource/mcp": self._metadata}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":   # this server speaks HTTP only: nothing else gets past the door without a credential
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        answer = self.open.get(scope.get("path", ""))
        if answer is not None:
            await reply(send, *await anyio.to_thread.run_sync(answer))
            return
        headers = {name: value.decode("latin-1") for name, value in scope.get("headers") or []}
        credential = headers.get(b"authorization", "")
        client = str((scope.get("client") or ("",))[0] or "")
        try:
            # in a worker thread: a directory that is slow to answer must not hold up everybody else's requests
            user, method = await anyio.to_thread.run_sync(self.authenticator.authenticate, credential)
            if self.settings.allowed_users and user not in self.settings.allowed_users:
                self._rejected(f"user {user} is not in ALLOWED_USERS", client)
                await reply(send, 403, {"error": "user is not allowed to use this server"})
                return
        except AuthThrottled as exc:
            self._rejected(str(exc), client)
            await reply(send, 429, {"error": "too many failed sign-ins; try again later"}, {"retry-after": str(exc.retry_after)})
            return
        except AuthError as exc:
            self._rejected(str(exc), client)
            # every challenge the server accepts, each in its own header
            await reply(send, 401, {"error": "authentication required"}, None, [("www-authenticate", c) for c in self.authenticator.challenges()])
            return
        log.debug("authenticated %s via %s", user, method)
        session = headers.get(b"x-query-session", "")
        # Only a server that reaches Semantic Search keeps the credential, and only one Knox can sign in with: a
        # sign-in server's token was issued for this server and goes nowhere else.
        hand_on = self.settings.semantic_search and method in ("knox", "ldap")
        with acting_as(user, session if SESSION_RE.match(session) else "", credential if hand_on else "", client):
            await self.app(scope, receive, send)

    def _rejected(self, reason: str, client: str) -> None:
        log.warning("authentication rejected: %s", reason)
        if self.audit:
            self.audit.rejected(reason, client)

    def _health(self):
        return 200, self.health()

    def _ready(self):
        try:
            missing = self.ready()
        except Exception as exc:
            log.warning("not ready: %s", exc)
            missing = "the server's own identity"
        return (503, {"status": "not ready", "missing": missing}) if missing else (200, {"status": "ready"})

    def _metadata(self):
        """What a client needs to get a token (RFC 9728). `authorization_servers` lists only a standard sign-in server,
        which a client can sign a user in with by itself. Knox is not one: where its tokens are had is said apart."""
        settings = self.settings
        document = {"resource": settings.resource_url,
                    "authorization_servers": [settings.oauth_issuer] if self.authenticator.oauth else [],
                    "bearer_methods_supported": ["header"]}
        if self.authenticator.oauth and settings.oauth_scopes:
            document["scopes_supported"] = settings.oauth_scopes
        if self.authenticator.knox and settings.knox_token_url:
            document["knox_token_url"] = settings.knox_token_url
        return 200, document


async def reply(send, status: int, body: dict, headers: dict | None = None, repeated: list | None = None) -> None:
    """Answer a request with JSON, without the MCP application."""
    payload = json.dumps(body).encode()
    out = [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]
    out += [(name.encode(), value.encode()) for name, value in list((headers or {}).items()) + list(repeated or [])]
    await send({"type": "http.response.start", "status": status, "headers": out})
    await send({"type": "http.response.body", "body": payload})
