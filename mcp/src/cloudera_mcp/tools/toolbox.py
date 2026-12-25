"""What the tools share: how one is registered and recorded, and the checks on what a caller passes in."""
from __future__ import annotations

import collections
import fnmatch
import functools
import inspect
import re
import time

import anyio
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from ..auth.context import require_user
from ..errors import QueryRejected
from ..messages import DEFAULTS

GUID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
NAME_RE = re.compile(r"^[A-Za-z0-9_.@:\-]{1,256}$")
# Every tool reads and none writes; the cluster it reads is a closed set of systems, not the open web.
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def guid(value: str) -> str:
    if not GUID_RE.match(value or ""):
        raise ValueError(f"invalid guid: {value!r}")
    return value


def name(value: str, what: str) -> str:
    if not NAME_RE.match(value or ""):
        raise ValueError(f"invalid {what}: {value!r}")
    return value


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(int(value), high))


async def run(fn, *args):
    """Run blocking work in a worker thread; the caller's context (the user) is carried over."""
    return await anyio.to_thread.run_sync(fn, *args)


class RateLimit:
    """At most so many tool calls a minute for one user, counted over the last 60 seconds. 0: no limit."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.calls: dict[str, collections.deque] = {}

    def allow(self, user: str, now: float | None = None) -> bool:
        if self.per_minute <= 0:
            return True
        now = time.monotonic() if now is None else now
        recent = self.calls.setdefault(user, collections.deque())
        while recent and recent[0] <= now - 60:
            recent.popleft()
        if len(recent) >= self.per_minute:
            return False
        recent.append(now)
        return True


class Toolbox:
    """Registers the tools of one server. A tool is an async function whose name is the tool's name and whose
    docstring is its description; its parameters may only use built-in types, as the wrapper below is what the MCP
    library inspects. A client is told that much of a tool: the description, and the name, type and default of each
    argument.

    `arguments` says what each argument is, in a line, and `returns` what comes back, field by field. Both are
    written for people and are not sent to clients: the tool reference is built from them (docgen/tools.py). Every
    argument has its line, and the tests hold every result against `returns`. A tool that passes on a service's own
    record names no fields and says what the record is under "*"."""

    def __init__(self, mcp, settings, audit):
        self.mcp, self.settings, self.audit = mcp, settings, audit
        self.disabled = list(settings.disabled_tools)   # names, or patterns with * (ranger_*)
        self.rate = RateLimit(settings.rate_limit_per_minute)
        self.registered: list[str] = []
        self.skipped: list[str] = []
        self.returns: dict[str, dict[str, str]] = {}
        self.arguments: dict[str, dict[str, str]] = {}

    def tool(self, title: str, *, returns: dict[str, str], arguments: dict[str, str] | None = None):
        def decorate(fn):
            tool_name = fn.__name__
            self.returns[tool_name], self.arguments[tool_name] = returns, arguments or {}
            taken = list(inspect.signature(fn).parameters)
            if set(self.arguments[tool_name]) != set(taken):
                raise ValueError(f"{tool_name}: `arguments` describes {sorted(self.arguments[tool_name])}, the function takes {sorted(taken)}")
            if any(fnmatch.fnmatchcase(tool_name, pattern) for pattern in self.disabled):
                self.skipped.append(tool_name)
                return fn

            @functools.wraps(fn)
            async def recorded(**arguments):
                started = time.monotonic()
                if not self.rate.allow(require_user()):
                    refused = QueryRejected(DEFAULTS["server.rate_limited"], "server.rate_limited")
                    self.audit.call(tool_name, arguments, started, error=refused)
                    raise ToolError(str(refused)) from refused
                try:
                    result = await fn(**arguments)
                except Exception as exc:
                    self.audit.call(tool_name, arguments, started, error=exc)
                    # What a tool raises is written for the person who asked (a refusal and its code, what a service
                    # answered). The MCP library passes on the text of a ToolError only, so every error leaves as one.
                    raise ToolError(str(exc)) from exc
                self.audit.call(tool_name, arguments, started, result=result)
                return result

            recorded.__doc__ = inspect.cleandoc(fn.__doc__ or "")   # what a client reads: without the indentation of the source
            self.mcp.tool(title=title, annotations=READ_ONLY)(recorded)
            self.registered.append(tool_name)
            return recorded
        return decorate

    def check_disabled(self) -> None:
        unknown = sorted(pattern for pattern in self.disabled if not fnmatch.filter(self.skipped, pattern))
        if unknown:
            raise ValueError(f"DISABLED_TOOLS names tools this server does not have: {', '.join(unknown)} "
                             f"(it has: {', '.join(sorted(self.registered + self.skipped))})")
