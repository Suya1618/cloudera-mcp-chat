"""A token from a standard sign-in server: `Authorization: Bearer <JWT>` (OAuth 2.1, OpenID Connect).

This server signs nobody in. It is the protected resource: it tells a client where the sign-in server is (the metadata
in caller.py, RFC 9728), and here checks, offline, the token that server then issued:

  signed by OAUTH_ISSUER   with one of the keys it publishes (found from the issuer, or OAUTH_JWKS_URL / OAUTH_JWKS_FILE)
  issued by OAUTH_ISSUER   the `iss` claim, compared exactly
  issued for this server   the `aud` claim: OAUTH_AUDIENCE, or else this server's own address. A token issued for
                           another service is refused, whoever its user is.
  not expired

Then the person the token names is given the name the cluster knows them by (UserNames).
"""
from __future__ import annotations

import threading
import time
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

import jwt
import requests

from ..errors import AuthError, AuthUnavailable
from .context import USERNAME_RE
from .keys import EC_ALGORITHMS, RSA_ALGORITHMS, SigningKeys

TOKEN_ALGORITHMS = RSA_ALGORITHMS + EC_ALGORITHMS
# A sign-in server that could not be found is not asked again on every request that arrives meanwhile.
DISCOVERY_RETRY_SECONDS = 30


def is_safe_address(url: str) -> bool:
    """https, or plain http to this machine itself (a sign-in server run beside this one while developing)."""
    parts = urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1"))


def metadata_addresses(issuer: str) -> list[str]:
    """Where an issuer may publish what it is, in the order they are to be tried (RFC 8414, OpenID Connect Discovery)."""
    parts = urlsplit(issuer)
    origin, path = f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")
    if not path:
        return [f"{origin}/.well-known/oauth-authorization-server", f"{origin}/.well-known/openid-configuration"]
    return [f"{origin}/.well-known/oauth-authorization-server{path}", f"{origin}/.well-known/openid-configuration{path}",
            f"{origin}{path}/.well-known/openid-configuration"]


def find_keys_address(issuer: str, fetch) -> str:
    """The address of the issuer's signing keys (`jwks_uri`), read from what the issuer publishes about itself."""
    tried = []
    for address in metadata_addresses(issuer):
        try:
            document = fetch(address)
        except Exception as exc:
            tried.append(f"{address}: {exc}")
            continue
        if not isinstance(document, dict) or not document.get("jwks_uri"):
            tried.append(f"{address}: no jwks_uri in the answer")
            continue
        if document.get("issuer") != issuer:   # a document that speaks for another issuer is not this one's
            raise AuthUnavailable(f"{address} gives its issuer as {document.get('issuer')!r}, not OAUTH_ISSUER {issuer!r}: "
                                  "write OAUTH_ISSUER exactly as the sign-in server writes it")
        keys = str(document["jwks_uri"])
        if not is_safe_address(keys):
            raise AuthUnavailable(f"{address} gives a key address that is not https: {keys!r}")
        return keys
    raise AuthUnavailable("the sign-in server's keys could not be found from OAUTH_ISSUER (" + "; ".join(tried) + "). "
                          "Set OAUTH_JWKS_URL or OAUTH_JWKS_FILE if it publishes them elsewhere")


def load_user_map(path: str) -> dict[str, str]:
    """OAUTH_USER_MAP_FILE: a TOML file with one table, `[users]`, of `"name at the sign-in server" = "cluster name"`."""
    try:
        document = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"OAUTH_USER_MAP_FILE cannot be read: {exc}") from exc
    users = document.get("users")
    if not isinstance(users, dict) or set(document) != {"users"}:
        raise ValueError('OAUTH_USER_MAP_FILE must hold one table, [users], of "name at the sign-in server" = "cluster name"')
    wrong = [name for name, user in users.items() if not (isinstance(user, str) and USERNAME_RE.match(user))]
    if wrong:
        raise ValueError(f"OAUTH_USER_MAP_FILE: not a cluster user name, the value written for {wrong[0]!r}")
    return {name.casefold(): user for name, user in users.items()}


class UserNames:
    """The cluster's name for the person a token names.

    The claim OAUTH_USER_CLAIM says who a token is for, in the sign-in server's words: often an address such as
    kim@example.com, where the cluster knows the same person as kim. In this order:

      1. OAUTH_USER_MAP_FILE names the person: the name written there.
      2. The value is an address in one of OAUTH_USER_DOMAINS: the part before the @, in lower case.
      3. Otherwise the value as it is.

    What comes out must be a user name. An address in a domain nobody listed is refused: nobody is guessed at, since
    the same words before the @ in another domain are another person.
    """

    def __init__(self, settings):
        self.claim = settings.oauth_user_claim
        self.domains = {domain.casefold() for domain in settings.oauth_user_domains}
        self.path = Path(settings.oauth_user_map_file) if settings.oauth_user_map_file else None
        self._read_at, self._map = None, {}

    def mapped(self) -> dict[str, str]:
        if self.path is None:
            return {}
        try:
            changed = self.path.stat().st_mtime_ns
            if changed != self._read_at:   # read again only after the file was replaced
                self._map, self._read_at = load_user_map(str(self.path)), changed
        except (OSError, ValueError) as exc:   # nobody is let in under a table that cannot be read
            raise AuthUnavailable(str(exc)) from exc
        return self._map

    def of(self, claims: dict) -> str:
        value = claims.get(self.claim)
        if not isinstance(value, str) or not value.strip():
            raise AuthError(f"the token has no {self.claim} claim to tell its user by (OAUTH_USER_CLAIM)")
        value = value.strip()
        user = self.mapped().get(value.casefold())
        if user is None:
            name, at, domain = value.rpartition("@")
            user = name.lower() if at and domain.casefold() in self.domains else value
        if not USERNAME_RE.match(user):
            raise AuthError(f"the token's user {value!r} has no cluster user name: list its domain in OAUTH_USER_DOMAINS "
                            "or name the person in OAUTH_USER_MAP_FILE")
        return user


class OAuthVerifier:
    """Offline verification of a token the sign-in server issued: signature, issuer, audience and expiry."""

    def __init__(self, settings, fetch=None):
        self.settings = settings
        self.issuer = settings.oauth_issuer
        self.audiences = list(settings.oauth_audiences)
        self.leeway = settings.oauth_leeway_seconds
        self.names = UserNames(settings)
        self._fetch = fetch or self._get
        self._keys: SigningKeys | None = None
        self._failed: tuple[float, str] | None = None
        self._lock = threading.Lock()

    def _get(self, address: str):
        response = requests.get(address, headers={"Accept": "application/json"}, timeout=self.settings.http_timeout_seconds,
                                verify=self.settings.ca_bundle or True, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError(f"HTTP {response.status_code}")
        return response.json()

    def keys(self) -> SigningKeys:
        with self._lock:
            if self._keys is None:
                if self._failed and time.monotonic() - self._failed[0] < DISCOVERY_RETRY_SECONDS:
                    raise AuthUnavailable(self._failed[1])
                settings = self.settings
                try:
                    url = "" if settings.oauth_jwks_file else (settings.oauth_jwks_url or find_keys_address(self.issuer, self._fetch))
                except AuthUnavailable as exc:
                    self._failed = (time.monotonic(), str(exc))
                    raise
                self._keys, self._failed = SigningKeys(url, settings.oauth_jwks_file, settings, "the sign-in server"), None
            return self._keys

    def issued(self, token: str) -> bool:
        """Whether a token says it is this sign-in server's. Unchecked: only to choose who is to check it."""
        try:
            return jwt.decode(token, options={"verify_signature": False}).get("iss") == self.issuer
        except Exception:
            return False

    def verify(self, token: str) -> str:
        """The cluster user a token was issued to. AuthError for a token that is not the sign-in server's, was issued
        for another service, has expired, or names somebody the cluster has no name for."""
        try:
            claims = jwt.decode(token, self.keys().for_token(token), algorithms=list(TOKEN_ALGORITHMS), issuer=self.issuer,
                                audience=self.audiences, leeway=self.leeway, options={"require": ["exp", "iss", "aud"]})
        except AuthError:
            raise
        except Exception as exc:
            raise AuthError(f"sign-in server token rejected: {exc}") from exc
        return self.names.of(claims)

    def warm(self) -> list[str]:
        """The ids of the signing keys, read now: a server that cannot get them should say so when it starts."""
        return [key.key_id for key in self.keys().all()]
