"""Authenticated REST calls to Ranger Admin and Atlas, run as the calling user with `doAs`."""
from __future__ import annotations

import logging
import re
import threading
import time
from http.cookiejar import CookiePolicy
from urllib.parse import urlsplit

import requests

from ..auth.backend import basic_header, kerberos_reason, spnego_token
from ..errors import UpstreamError

log = logging.getLogger("cloudera_mcp.http")

# A gateway that could not reach the service, or a service that is starting. Worth asking once more.
PASSING_STATUSES = (502, 503, 504)
WAIT_BEFORE_ASKING_AGAIN = 0.3


class NoCookies(CookiePolicy):
    """No cookie is kept and none is sent. Ranger Admin and Atlas answer a request with a session cookie, and a request
    that carries one runs as the user who started that session, whatever user it names (doAs). A connection that kept
    the cookie would therefore run the next user's request as the user before. Each request signs in by itself."""
    netscape = True
    rfc2965 = hide_cookie2 = False

    def set_ok(self, cookie, request) -> bool:
        return False

    def return_ok(self, cookie, request) -> bool:
        return False

    def domain_return_ok(self, domain, request) -> bool:
        return False

    def path_return_ok(self, path, request) -> bool:
        return False


def cause(exc: Exception) -> str:
    """The one line that matters in a connection error, which the HTTP library wraps in several of its own."""
    inner = getattr(exc.args[0] if exc.args else None, "reason", None) or exc
    return re.sub(r"^(<[^>]*>|HTTPS?Connection\w*\([^)]*\)): ", "", " ".join(str(inner).split()))[:200]


class ClusterHttp:
    def __init__(self, settings, kerberos=None):
        self.settings = settings
        self.kerberos = kerberos
        self.verify = settings.ca_bundle or True
        self._local = threading.local()   # a requests session is not for sharing between threads: each thread keeps its own

    def _session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = self._local.session = requests.Session()   # keeps the TLS connection open for the next call
            session.cookies.set_policy(NoCookies())               # and nothing else: see NoCookies
        return session

    def _auth_header(self, url: str) -> str:
        if self.settings.backend_auth == "kerberos":
            self.kerberos.ensure()
            host = urlsplit(url).hostname
            try:
                return "Negotiate " + spnego_token("HTTP", host)
            except Exception:
                self.kerberos.ensure(force=True)   # the ticket was removed or has run out early: get a new one, once
                try:
                    return "Negotiate " + spnego_token("HTTP", host)
                except ImportError:
                    raise
                except Exception as exc:
                    # Most often the address in the settings: a name the service has no HTTP principal under.
                    raise UpstreamError(0, f"no Kerberos ticket for the service HTTP/{host}: {kerberos_reason(exc)[:300]}") from None
        return basic_header(self.settings.backend_user, self.settings.backend_password)

    def request(self, method: str, base_url: str, path: str, user: str, params: dict | None = None, body=None):
        """A call for a user. With IMPERSONATE on, the service runs it as that user (doAs)."""
        query = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        if self.settings.impersonate:
            if not user:
                raise RuntimeError("no user to make the request as")   # never fall back to the server's own account
            query["doAs"] = user
        return self._send(method, f"{base_url}/{path.lstrip('/')}", query, body)

    def probe(self, base_url: str, path: str, user: str = ""):
        """For --check: a GET as the server itself, or for a user when one is named."""
        return self._send("GET", f"{base_url}/{path.lstrip('/')}", {"doAs": user} if user else {}, None)

    def _send(self, method: str, url: str, query: dict, body):
        headers = {"Accept": "application/json", "X-Requested-By": "cloudera-mcp"}
        renewed = asked_again = False
        while True:
            headers["Authorization"] = self._auth_header(url)
            try:
                response = self._session().request(method, url, params=query, json=body, headers=headers,
                                                   timeout=self.settings.http_timeout_seconds, verify=self.verify, allow_redirects=False)
            except requests.ConnectionError as exc:
                # This server only reads, so a request can always be sent again: once, for a connection that was
                # closed while it sat idle or a service that is restarting.
                if asked_again:
                    raise UpstreamError(0, f"could not reach {urlsplit(url).netloc}: {cause(exc)}") from None
                asked_again = True
                time.sleep(WAIT_BEFORE_ASKING_AGAIN)
                continue
            except requests.Timeout:
                raise UpstreamError(0, f"{urlsplit(url).netloc} did not answer within {self.settings.http_timeout_seconds} seconds") from None
            if response.status_code == 401 and self.kerberos and not renewed:
                renewed = True
                self.kerberos.ensure(force=True)  # possibly a stale ticket: renew once and retry
                continue
            if response.status_code in PASSING_STATUSES and not asked_again:
                asked_again = True
                time.sleep(WAIT_BEFORE_ASKING_AGAIN)
                continue
            return read(response)


def read(response, reason=None):
    """The JSON of an answer, None for an empty one, UpstreamError for a refusal or for anything that is not JSON."""
    if response.status_code >= 400:
        raise UpstreamError(response.status_code, (reason or _error_text)(response))
    if not response.content:
        return None
    try:
        return response.json()
    except ValueError:
        raise UpstreamError(response.status_code, "non-JSON response: " + response.text[:200]) from None


def _error_text(response) -> str:
    try:
        data = response.json()
    except ValueError:
        text = response.text
        if "<title>" in text:
            text = text.split("<title>", 1)[1].split("</title>", 1)[0]
        return text.strip()[:300]
    if isinstance(data, dict):
        for key in ("msgDesc", "errorMessage", "message"):
            if data.get(key):
                return str(data[key])[:300]
        remote = data.get("RemoteException")
        if isinstance(remote, dict) and remote.get("message"):
            return str(remote["message"])[:300]
    return str(data)[:300]
