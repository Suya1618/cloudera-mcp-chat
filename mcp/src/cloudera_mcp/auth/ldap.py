"""A user name and password: `Authorization: Basic <user:password>`. Verified by binding to LDAP as that user."""
from __future__ import annotations

import hashlib
import hmac
import os
import ssl
import threading
import time

from ..errors import AuthError, AuthThrottled, AuthUnavailable
from .context import USERNAME_RE, directory_profile

MOST_THROTTLED_NAMES = 10_000


class FailureThrottle:
    """Counts wrong passwords by user name. Past the limit, sign-ins under that name are refused until the window
    has passed, without asking the directory: the account is not locked there, and a guesser gets no more tries."""

    def __init__(self, limit: int, window: int):
        self.limit, self.window = limit, window
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def wait(self, user: str, now: float | None = None) -> int:
        """Seconds until a sign-in under this name is looked at again; 0 when it may be tried now."""
        if self.limit <= 0:
            return 0
        now = time.monotonic() if now is None else now
        with self._lock:
            recent = [at for at in self._failures.get(user, ()) if at > now - self.window]
            if recent:
                self._failures[user] = recent
            else:
                self._failures.pop(user, None)
            return int(recent[0] + self.window - now) + 1 if len(recent) >= self.limit else 0

    def failed(self, user: str, now: float | None = None) -> None:
        if self.limit <= 0:
            return
        now = time.monotonic() if now is None else now
        with self._lock:
            if len(self._failures) >= MOST_THROTTLED_NAMES:   # made-up names must not fill the memory
                self._failures = {name: times for name, times in self._failures.items() if times[-1] > now - self.window}
            self._failures.setdefault(user, []).append(now)


class LdapAuthenticator:
    """Verify a user name and password with a simple bind. Successful binds are cached briefly."""

    def __init__(self, settings):
        self.url = settings.ldap_url
        self.pattern = settings.ldap_user_dn_pattern
        self.ca_bundle = settings.ca_bundle
        self.timeout = settings.ldap_timeout_seconds
        self.cache_seconds = settings.ldap_cache_seconds
        self.profile_attributes = dict(getattr(settings, "ldap_profile_attributes", None) or {})
        self.throttle = FailureThrottle(settings.auth_failure_limit, settings.auth_failure_window_seconds)
        self._salt = os.urandom(16)
        self._cache: dict[str, tuple[bytes, float]] = {}
        self._lock = threading.Lock()

    def _digest(self, user: str, password: str) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), self._salt + user.encode(), 20_000)

    def _bind(self, user: str, password: str) -> None:
        import ldap3
        from ldap3.core.exceptions import LDAPException

        tls = None
        if self.url.lower().startswith("ldaps://"):
            tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=self.ca_bundle or None)
        server = ldap3.Server(self.url, tls=tls, connect_timeout=self.timeout, get_info=ldap3.NONE)
        dn = self.pattern.replace("{user}", user)
        try:
            conn = ldap3.Connection(server, user=dn, password=password, authentication=ldap3.SIMPLE,
                                    receive_timeout=self.timeout, raise_exceptions=False)
            ok = conn.bind()
            result = conn.result
            if ok and self.profile_attributes:
                # the account reads its own entry: nothing is looked up with a service account
                found = {}
                if conn.search(dn, "(objectClass=*)", search_scope=ldap3.BASE, attributes=list(self.profile_attributes.values())) and conn.entries:
                    values = {k.lower(): v for k, v in conn.entries[0].entry_attributes_as_dict.items()}
                    for name, attribute in self.profile_attributes.items():
                        value = values.get(attribute.lower())
                        if isinstance(value, (list, tuple)):
                            value = value[0] if value else None
                        if value not in (None, ""):
                            found[name] = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
                directory_profile[user] = found
            conn.unbind()
        except LDAPException as exc:
            raise AuthUnavailable(f"LDAP unavailable: {exc}") from exc
        if not ok:
            raise AuthError(f"LDAP bind failed for {user}: {result.get('description')}")

    def reach(self) -> None:
        """For --check: open a connection to the directory (with TLS when it is ldaps) without signing in."""
        import ldap3
        from ldap3.core.exceptions import LDAPException

        tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=self.ca_bundle or None) if self.url.lower().startswith("ldaps://") else None
        server = ldap3.Server(self.url, tls=tls, connect_timeout=self.timeout, get_info=ldap3.NONE)
        try:
            connection = ldap3.Connection(server, receive_timeout=self.timeout, raise_exceptions=False)
            connection.open()
            connection.unbind()
        except LDAPException as exc:
            raise AuthUnavailable(f"LDAP unavailable at {self.url}: {exc}") from exc

    def verify(self, user: str, password: str) -> str:
        if not USERNAME_RE.match(user):
            raise AuthError("invalid user name")
        if not password:
            raise AuthError("empty password")  # an empty password would be an anonymous bind
        now = time.monotonic()
        digest = self._digest(user, password)
        with self._lock:
            cached = self._cache.get(user)
        if cached and cached[1] > now and hmac.compare_digest(cached[0], digest):
            return user   # a person who is signed in keeps working while somebody else guesses at their name
        wait = self.throttle.wait(user)
        if wait:
            raise AuthThrottled(user, wait)
        try:
            self._bind(user, password)
        except AuthUnavailable:
            raise             # the directory was not asked: this was not a wrong password
        except AuthError:
            self.throttle.failed(user)
            raise
        if self.cache_seconds > 0:
            with self._lock:
                self._cache[user] = (digest, now + self.cache_seconds)
        return user
