"""What can go wrong, by kind.

Every kind is defined once, here, so that any part of the server can tell them apart (the audit record, the tools,
the front door) without reaching into the part that raised it.

  QueryRejected     a statement or an argument this server does not accept
  UpstreamError     a cluster service refused or failed a request
  AuthError         the caller's credential was not accepted (AuthUnavailable, AuthThrottled: why not)
  PolicyError       the policy file cannot be used as written
"""
from __future__ import annotations

from .messages import refusal


class QueryRejected(ValueError):
    """A statement this server does not run. With a `code` the text is written for the person who asked, and the
    error reads `refused[code]: text` so that a client can tell which refusal it is (see messages.py)."""

    def __init__(self, text: str, code: str = ""):
        super().__init__(refusal(code, text) if code else text)
        self.code, self.text = code, text


class UpstreamError(RuntimeError):
    """A service refused or failed a request (its HTTP status), or did not answer at all (status 0)."""

    def __init__(self, status: int, message: str):
        super().__init__(f"HTTP {status}: {message}" if status else message)
        self.status = status


class AuthError(Exception):
    """The presented credential was not accepted."""


class AuthUnavailable(AuthError):
    """The credential could not be checked: the directory did not answer. Says nothing about the password."""


class AuthThrottled(AuthError):
    """Too many wrong passwords for this user name: sign-ins under it are refused for a while."""

    def __init__(self, user: str, retry_after: int):
        super().__init__(f"too many failed sign-ins for {user}: refused for {retry_after} more seconds")
        self.retry_after = retry_after


class PolicyError(ValueError):
    """The policy file cannot be used as written. The server does not start with it."""
