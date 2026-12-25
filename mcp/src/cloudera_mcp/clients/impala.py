"""Impala over HiveServer2-HTTP, one short connection per call, run as the calling user.

The server authenticates as its own identity (Kerberos proxy principal, or an LDAP service account) and names
the caller in the HTTP path: `cliservice?doAs=<user>`. Impala checks the server's identity against
`authorized_proxy_user_config` and runs the session as the caller, so Ranger authorizes the caller.
"""
from __future__ import annotations

import logging
import re
import time
from urllib.parse import urlencode

from ..auth.backend import kerberos_reason, looks_like_ticket_problem
from ..errors import QueryRejected
from ..messages import DEFAULTS

log = logging.getLogger("cloudera_mcp.impala")


class Impala:
    def __init__(self, settings, kerberos=None):
        self.settings = settings
        self.kerberos = kerberos
        self._turn = 0   # which coordinator is asked first next time
        # The cluster stops a statement the caller has stopped waiting for; a site may set its own limit, or 0 for none.
        self.options = {"EXEC_TIME_LIMIT_S": str(settings.impala_timeout_seconds), **settings.impala_query_options}

    def http_path(self, user: str) -> str:
        path = self.settings.impala_http_path.lstrip("/")
        if not (self.settings.impersonate and user):
            return path
        return path + ("&" if "?" in path else "?") + urlencode({"doAs": user})

    def _connect(self, host: str, user: str):
        from impala.dbapi import connect

        s = self.settings
        common = dict(host=host, port=s.impala_port, database=s.impala_database or None, timeout=s.impala_timeout_seconds, use_ssl=s.impala_use_ssl,
                      ca_cert=s.ca_bundle or None, verify_cert=s.impala_use_ssl,
                      use_http_transport=True, http_path=self.http_path(user), retries=1)
        if s.backend_auth == "kerberos":
            self.kerberos.ensure()
            return connect(auth_mechanism="GSSAPI", kerberos_service_name=s.impala_krb_service, krb_host=host, **common)
        return connect(auth_mechanism="LDAP", user=s.backend_user, password=s.backend_password, **common)

    def _session_on(self, host: str, user: str):
        """A connection and its cursor. Over HTTP nothing reaches the coordinator before the cursor opens the session,
        so a coordinator that is down only shows here."""
        connection = self._connect(host, user)
        try:
            return connection, connection.cursor()
        except Exception:
            _close(connection)
            raise

    def open_session(self, user: str):
        """Ask each coordinator once, starting after the one that answered last."""
        if self.settings.impersonate and not user:
            raise RuntimeError("no user to run the statement as")   # never fall back to the server's own account
        hosts = self.settings.impala_hosts
        first, last, renewed = self._turn, None, False
        for step in range(len(hosts)):
            host = hosts[(first + step) % len(hosts)]
            try:
                try:
                    session = self._session_on(host, user)
                except Exception as exc:
                    if not (self.kerberos and not renewed and looks_like_ticket_problem(exc)):
                        raise
                    renewed = True
                    self.kerberos.ensure(force=True)   # the ticket may have gone stale: get a new one and ask once more
                    session = self._session_on(host, user)
                self._turn = (first + step + 1) % len(hosts)
                return session
            except Exception as exc:
                last = exc
                if "not authorized to delegate" in str(exc):   # every coordinator would say the same
                    raise RuntimeError(f"Impala does not let this server act for {user}: register the server's account in "
                                       f"Impala's proxy user configuration (authorized_proxy_user_config). {str(exc)[:300]}") from None
                log.warning("impala coordinator %s did not open a session for %s: %s", host, user, str(exc)[:300])
        raise RuntimeError(f"could not reach Impala (asked {len(hosts)} coordinator(s)): {kerberos_reason(last)[:500]}")

    def probe(self, host: str, user: str = "") -> tuple[str, str]:
        """For --check: the account one coordinator runs a session as, and its version. With a user the session is
        opened for that user; without, it is the server's own."""
        connection, cursor = self._session_on(host, user)
        try:
            cursor.execute("SELECT effective_user(), version()")
            who, version = cursor.fetchall()[0]
            return str(who), str(version).split("\n")[0].split(" (")[0]
        finally:
            _close(cursor)
            _close(connection)

    def run(self, user: str, sql: str, limit: int) -> dict:
        started = time.monotonic()
        connection, cursor = self.open_session(user)
        try:
            try:
                cursor.execute(sql, configuration=self.options)
                columns = [described[0] for described in cursor.description or []]
                # One more than asked for tells whether there were more. Impala may only do the work when the rows are
                # asked for, so the time limit can run out here as well as above.
                rows = cursor.fetchmany(limit + 1) if columns else []
            except Exception as exc:
                raise explained(exc) from None
            more = len(rows) > limit
            del rows[limit:]
            return {
                "columns": columns,
                "rows": [[_plain(value) for value in row] for row in rows],
                "row_count": len(rows),
                "truncated": more,
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        finally:
            _close(cursor)
            _close(connection)


def _close(thing) -> None:
    try:
        thing.close()
    except Exception:
        pass


def explained(exc: Exception) -> Exception:
    """An error of Impala said in a way the caller can act on, where Impala's own words would mislead."""
    text = str(exc)
    if "expired due to execution time limit" in text:
        return QueryRejected(DEFAULTS["query.timeout"], "query.timeout")
    unknown = unknown_function(text)
    return RuntimeError(unknown) if unknown else exc


FUNCTION_LOOKUP = re.compile(r"AuthorizationException: User '[^']*' does not have privileges to \w+ functions in: ([\w.]+)", re.I)


def unknown_function(message: str) -> str:
    """Impala looks up a name it does not know as a function as one of the database's own functions, and reports
    that lookup as a missing privilege. Said that way, the caller is told the account may not read the data, when
    the statement only used a function Impala does not have. Empty when the message is anything else."""
    found = FUNCTION_LOOKUP.search(message or "")
    if not found:
        return ""
    name = found.group(1).rsplit(".", 1)[-1]
    return (f"Statement error, not a permission problem: {name}() is not an Impala built-in function. "
            f"Rewrite the statement with Impala built-in functions.")


def _plain(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)
