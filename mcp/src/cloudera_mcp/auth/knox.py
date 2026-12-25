"""A Knox token: `Authorization: Bearer <Knox JWT>`. Verified offline against Knox's signing keys; `sub` is the user."""
from __future__ import annotations

import jwt

from ..errors import AuthError
from .keys import RSA_ALGORITHMS, SigningKeys

# Knox signs with an RSA key. Only signatures made with such a key are accepted, so a token cannot name a weaker scheme.
TOKEN_ALGORITHMS = RSA_ALGORITHMS


class KnoxVerifier:
    """Offline verification of a Knox-issued JWT: signature, expiry, and issuer and audience when they are configured."""

    def __init__(self, settings):
        self.keys = SigningKeys(settings.knox_jwks_url, settings.knox_jwks_file, settings)
        self.expected = {"issuer": settings.knox_issuer or None, "audience": settings.knox_audience or None}
        self.leeway = settings.knox_leeway_seconds

    def verify(self, token: str) -> str:
        """The user a token was issued to. AuthError for a token that is not Knox's, has expired, or is for someone else."""
        try:
            claims = jwt.decode(token, self.keys.for_token(token), algorithms=list(TOKEN_ALGORITHMS), leeway=self.leeway,
                                options={"require": ["exp", "sub"], "verify_iss": self.expected["issuer"] is not None,
                                         "verify_aud": self.expected["audience"] is not None},
                                **self.expected)
        except AuthError:
            raise
        except Exception as exc:
            raise AuthError(f"Knox token rejected: {exc}") from exc
        return str(claims["sub"])

    def warm(self) -> list[str]:
        """The ids of the signing keys, read now: a server that cannot get them should say so when it starts."""
        return [key.key_id for key in self.keys.all()]
