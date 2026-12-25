"""stdio-to-HTTP bridge for MCP clients that can only launch local stdio servers (for example Agent Studio).

It exposes the remote server's tools over stdio and forwards each call with the user's own credential:

  CLOUDERA_MCP_URL          https://host:8770/mcp                     (required)
  CLOUDERA_MCP_TOKEN        a Knox JWT                                 -> Authorization: Bearer
  CLOUDERA_MCP_USER / CLOUDERA_MCP_PASSWORD                            -> Authorization: Basic (LDAP mode)
  KNOX_TOKEN_URL            Knox token endpoint that accepts SPNEGO    -> a fresh Knox JWT from the local
                            Kerberos ticket, renewed before it expires (needs the `kerberos` package)
  CLOUDERA_MCP_CA_BUNDLE    PEM bundle to trust; empty uses the system store

Nothing is written to stdout except MCP messages.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import ssl
import sys
import time
from urllib.parse import urlsplit

import anyio
import httpx2
import mcp.types as types
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types.version import LATEST_MODERN_VERSION

from . import __version__

log = logging.getLogger("cloudera_mcp.bridge")


class Credential(httpx2.Auth):
    """Adds the Authorization header to every request, refreshing a Kerberos-derived Knox token when needed."""

    def __init__(self, env=os.environ, verify=True):
        self.token = env.get("CLOUDERA_MCP_TOKEN", "").strip()
        self.user = env.get("CLOUDERA_MCP_USER", "").strip()
        self.password = env.get("CLOUDERA_MCP_PASSWORD", "")
        self.knox_token_url = env.get("KNOX_TOKEN_URL", "").strip()
        self.verify = verify
        self._expires = 0.0
        if self.token:
            self.mode = "token"
        elif self.user and self.password:
            self.mode = "basic"
        elif self.knox_token_url:
            self.mode = "kerberos"
        else:
            raise SystemExit("Set CLOUDERA_MCP_TOKEN, or CLOUDERA_MCP_USER and CLOUDERA_MCP_PASSWORD, or KNOX_TOKEN_URL")

    def _knox_token(self) -> str:
        if self.token and time.time() < self._expires - 60:
            return self.token
        from .auth.backend import spnego_token

        negotiate = spnego_token("HTTP", urlsplit(self.knox_token_url).hostname)
        response = httpx2.get(self.knox_token_url, headers={"Authorization": f"Negotiate {negotiate}"},
                              verify=self.verify, timeout=30)
        response.raise_for_status()
        data = response.json()
        self.token = data["access_token"]
        payload = self.token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        self._expires = float(claims.get("exp", time.time() + 300))
        return self.token

    def header(self) -> str:
        if self.mode == "basic":
            return "Basic " + base64.b64encode(f"{self.user}:{self.password}".encode()).decode()
        if self.mode == "kerberos":
            return "Bearer " + self._knox_token()
        return "Bearer " + self.token

    def auth_flow(self, request):
        request.headers["Authorization"] = self.header()
        yield request


def _verify_setting(env=os.environ):
    bundle = env.get("CLOUDERA_MCP_CA_BUNDLE", "").strip()
    return ssl.create_default_context(cafile=bundle) if bundle else True


class RemoteFailed(Exception):
    """A request the remote server did not answer. The text is the reason, in a line for the person at the client."""


def innermost(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def explain(exc: BaseException, status: int = 0) -> str:
    """Why a request failed. `status` is the HTTP status of the remote server's last answer: the MCP client reports
    a refusal at the server's door (401, 403, 429) only as "an error response", without saying which."""
    exc = innermost(exc)
    hint = {401: "credential missing, wrong or expired", 403: "user not allowed",
            429: "too many failed sign-ins: try again later"}.get(status, "")
    if hint or status >= 500:
        return f"remote server answered HTTP {status}" + (f" ({hint})" if hint else "")
    return f"{type(exc).__name__}: {exc}"


def knows_only_the_earlier_way(exc: BaseException) -> bool:
    """Whether this is an older server's answer to a request made in the newest way: it does not know the revision."""
    exc = innermost(exc)
    return isinstance(exc, MCPError) and (exc.code == types.UNSUPPORTED_PROTOCOL_VERSION
                                          or "unsupported protocol version" in exc.error.message.lower())


def build_server(url: str, credential: Credential, verify) -> Server:
    # How the remote server is asked. The newest way (protocol revision 2026-07-28) is one request, with no handshake
    # before it. A server that does not know it says so, and is asked the earlier way from then on. The MCP client
    # could find this out by itself (mode="auto"), but it would ask twice at every call, and a wrong password would be
    # tried twice with it: a directory locks an account after so many wrong passwords.
    way = {"mode": LATEST_MODERN_VERSION}

    async def ask(call, last: dict):
        async def seen(response) -> None:
            last["status"] = response.status_code

        async with httpx2.AsyncClient(auth=credential, verify=verify, timeout=httpx2.Timeout(30, read=300),
                                      event_hooks={"response": [seen]}) as http:
            # the remote server's answer is passed on as it is: the client at the other end is the one to check it
            async with Client(streamable_http_client(url, http_client=http), mode=way["mode"],
                              validate_tool_results=False) as client:
                return await call(client)

    async def remote(call):
        """One request to the remote server, on a connection of its own. RemoteFailed when it could not be made."""
        last = {"status": 0}
        try:
            try:
                return await ask(call, last)
            except Exception as exc:
                if way["mode"] == "legacy" or not knows_only_the_earlier_way(exc):
                    raise
                log.info("the remote server does not know protocol revision %s: asking the earlier way", way["mode"])
                way["mode"] = "legacy"
                return await ask(call, last)
        except Exception as exc:  # noqa: BLE001 - reported to the client instead of killing the bridge
            raise RemoteFailed(explain(exc, last["status"])) from None

    async def list_tools(_context, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        try:
            return await remote(lambda client: client.list_tools(cursor=params.cursor if params else None))
        except RemoteFailed as exc:
            log.error("list_tools failed: %s", exc)
            raise MCPError(types.INTERNAL_ERROR, f"cloudera-mcp bridge: {exc}") from None

    async def call_tool(_context, params: types.CallToolRequestParams) -> types.CallToolResult:
        try:
            return await remote(lambda client: client.call_tool(params.name, params.arguments or {}))
        except RemoteFailed as exc:
            log.error("call_tool %s failed: %s", params.name, exc)
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=f"cloudera-mcp bridge: {exc}")], is_error=True)

    return Server("cloudera-mcp-bridge", version=__version__, on_list_tools=list_tools, on_call_tool=call_tool)


async def _serve() -> None:
    url = os.environ.get("CLOUDERA_MCP_URL", "").strip()
    if not url:
        raise SystemExit("CLOUDERA_MCP_URL is required, for example https://host:8770/mcp")
    verify = _verify_setting()
    server = build_server(url, Credential(verify=verify), verify)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main() -> int:
    logging.basicConfig(level=os.getenv("MCP_LOG_LEVEL", "WARNING").upper(), stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    anyio.run(_serve)
    return 0


if __name__ == "__main__":
    sys.exit(main())
