"""What a request carries to the tools once the caller is known.

The verified user name travels in a context variable. The tools do not see the credential, with one exception that a
site has to switch on: Semantic Search, which only Knox may reach for a user (see clients/semantic_search.py).
"""
from __future__ import annotations

import contextlib
import contextvars
import re

current_user: contextvars.ContextVar[str] = contextvars.ContextVar("cloudera_mcp_user")
# the session a request says it belongs to (X-Query-Session), for protections that compare a result with earlier ones
current_session: contextvars.ContextVar[str] = contextvars.ContextVar("cloudera_mcp_session", default="")
# the credential the caller presented. Set only when a service needs it handed on (Semantic Search through Knox: see
# clients/semantic_search.py), for the length of the request. It is never logged and never stored.
current_credential: contextvars.ContextVar[str] = contextvars.ContextVar("cloudera_mcp_credential", default="")
# the network address the request came from, for the audit record
current_client: contextvars.ContextVar[str] = contextvars.ContextVar("cloudera_mcp_client", default="")
# what the directory says about the accounts that signed in (see LDAP_PROFILE_ATTRIBUTES): {user: {name: value}}
directory_profile: dict[str, dict] = {}

SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def require_user() -> str:
    try:
        return current_user.get()
    except LookupError:
        raise RuntimeError("no authenticated user in context") from None


@contextlib.contextmanager
def acting_as(user: str, session: str = "", credential: str = "", client: str = ""):
    """For the length of one request: who it runs as, and what else the tools and the audit record need to know."""
    tokens = [(current_user, current_user.set(user)), (current_session, current_session.set(session)),
              (current_credential, current_credential.set(credential)), (current_client, current_client.set(client))]
    try:
        yield
    finally:
        for variable, token in reversed(tokens):
            variable.reset(token)
