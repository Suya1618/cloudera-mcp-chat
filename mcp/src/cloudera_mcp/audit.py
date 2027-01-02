"""A record of every tool call and every rejected sign-in, one JSON object a line.

It answers "who asked for what, when, and how did it end". What a tool returned is never written: the rows stay
with Impala. With AUDIT_LOG the lines go to that file, which is reopened when it is moved away (logrotate). Without
it they go to the server's own log under the name cloudera_mcp.audit.
"""
from __future__ import annotations

import datetime
import errno
import hashlib
import json
import logging
import logging.handlers
import os
import time

from .auth.context import current_client, current_session, current_user
from .errors import QueryRejected, UpstreamError

LONGEST_VALUE = 2000
LONGEST_ERROR = 300
DENIED_WORDS = ("authorizationexception", "does not have privileges", "not authorized", "access denied")


def _cut(value, most: int = LONGEST_VALUE):
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= most else text[:most] + f"... ({len(text)} characters)"


def outcome_of(error: BaseException | None) -> tuple[str, str]:
    """How a call ended, and the refusal code when there is one: ok, refused, invalid, denied, timeout, limited or error."""
    if error is None:
        return "ok", ""
    if isinstance(error, QueryRejected):
        if error.code == "query.timeout":
            return "timeout", error.code
        if error.code == "server.rate_limited":
            return "limited", error.code
        return ("refused", error.code) if error.code else ("invalid", "")
    if isinstance(error, UpstreamError) and error.status in (401, 403):
        return "denied", ""
    if any(word in str(error).lower() for word in DENIED_WORDS):
        return "denied", ""
    return ("invalid", "") if isinstance(error, (ValueError, TypeError)) else ("error", "")


def could_be_written(path: str) -> None:
    """Raises what opening the file to add to it would raise, and makes no file."""
    path = os.path.abspath(path)      # the name the handler opens
    try:
        os.close(os.open(path, os.O_WRONLY | os.O_APPEND))      # there already: opened as the server opens it, nothing written
    except FileNotFoundError:
        folder = os.path.dirname(os.path.realpath(path))      # of a link that leads to no file yet: where its file would be made
        if not os.path.isdir(folder):
            raise
        if not os.access(folder, os.W_OK | os.X_OK):      # the server would make the file here
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), path) from None


class AuditLog:
    def __init__(self, settings, checking: bool = False):
        self.arguments = settings.audit_log_arguments
        self.log = logging.getLogger("cloudera_mcp.audit")
        if checking:
            # A check writes no record, and leaves things as it found them. The file: one made by the account that ran
            # the check (root) is one the server's account cannot write, and the server does not start then. The
            # logger: it may be that of a server in this process.
            if settings.audit_log:
                could_be_written(settings.audit_log)
            return
        self.log.setLevel(logging.INFO)
        for handler in [h for h in self.log.handlers if isinstance(h, logging.handlers.WatchedFileHandler)]:
            self.log.removeHandler(handler)   # of an earlier server in this process
            handler.close()
        self.log.propagate = not settings.audit_log   # with a file, the file is the record: the lines are not repeated
        if settings.audit_log:
            handler = logging.handlers.WatchedFileHandler(settings.audit_log, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(message)s"))
            self.log.addHandler(handler)

    def write(self, event: str, **fields) -> None:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        line = {"time": now, "event": event, "user": current_user.get(""), "client": current_client.get(),
                "session": current_session.get()}
        line.update(fields)
        try:
            self.log.info(json.dumps({k: v for k, v in line.items() if v not in ("", None)}, ensure_ascii=False, default=str))
        except Exception:   # a record that cannot be written must not fail the call it describes
            logging.getLogger("cloudera_mcp").exception("could not write the audit record")

    def call(self, tool: str, arguments: dict, started: float, result=None, error: BaseException | None = None) -> None:
        outcome, code = outcome_of(error)
        fields: dict = {"tool": tool, "outcome": outcome, "code": code, "duration_ms": int((time.monotonic() - started) * 1000)}
        statement = arguments.get("query")
        if isinstance(statement, str):   # the same statement gives the same value: calls can be matched without the text
            fields["statement_sha256"] = hashlib.sha256(statement.encode()).hexdigest()[:16]
        if self.arguments:
            fields["arguments"] = {name: _cut(value) for name, value in arguments.items() if value not in ("", None)}
        if isinstance(result, dict):
            fields["rows"] = result.get("row_count")
            fields["truncated"] = result.get("truncated") or None
        if error is not None:
            fields["error"] = _cut(str(error), LONGEST_ERROR)
        self.write("tool_call", **fields)

    def rejected(self, reason: str, client: str) -> None:
        self.write("auth_rejected", client=client, reason=_cut(reason, LONGEST_ERROR))
