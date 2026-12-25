"""The public keys a token issuer signs with: read from a file, or fetched from the issuer and kept for a while.

Used for both kinds of token this server takes: Knox's (knox.py) and a standard sign-in server's (oauth.py).
"""
from __future__ import annotations

import json
import ssl
from pathlib import Path

import jwt

from ..errors import AuthError

# An issuer signs with a private key of its own. Only signatures made with such a key are accepted, so a token cannot
# name a weaker scheme: none at all, or one where the public key would pass for a shared secret.
RSA_ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512")
EC_ALGORITHMS = ("ES256", "ES384", "ES512")


class SigningKeys:
    """An issuer's public keys. `whose` names the issuer in what a refused caller's token is said to lack."""

    def __init__(self, url: str, file: str, settings, whose: str = "Knox"):
        self.whose = whose
        self.path = Path(file) if file else None
        self.remote = None
        self._read_at, self._from_file = None, []
        if self.path is None:
            self.remote = jwt.PyJWKClient(url, timeout=settings.http_timeout_seconds,
                                          ssl_context=ssl.create_default_context(cafile=settings.ca_bundle or None))

    def all(self) -> list:
        if self.remote is not None:
            return list(self.remote.get_jwk_set().keys)
        changed = self.path.stat().st_mtime_ns
        if changed != self._read_at:   # the file is read again only after it was replaced (a key rotation)
            self._from_file = list(jwt.PyJWKSet.from_dict(json.loads(self.path.read_text())).keys)
            self._read_at = changed
        return self._from_file

    def for_token(self, token: str):
        """The key a token says it was signed with. A token that names no key is checked against the only key there is."""
        wanted = jwt.get_unverified_header(token).get("kid")
        if self.remote is not None and wanted is not None:
            return self.remote.get_signing_key(wanted).key   # asks the issuer again when the key is new to it
        keys = self.all()
        for key in keys:
            if key.key_id == wanted or (wanted is None and len(keys) == 1):
                return key.key
        raise AuthError(f"the token names a signing key ({wanted!r}) that {self.whose}'s key set does not have")
