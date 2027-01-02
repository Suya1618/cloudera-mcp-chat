"""Entry point: a streamable-HTTP MCP server that many users share, each acting as themselves."""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from typing import NamedTuple

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from . import __version__, diagnose, policies
from .audit import AuditLog
from .auth.backend import KerberosIdentity
from .auth.caller import Authenticator, AuthMiddleware
from .clients.impala import Impala
from .clients.rest import ClusterHttp
from .clients.semantic_search import SemanticSearch
from .settings import Settings, load_env_file
from .tools import register

log = logging.getLogger("cloudera_mcp")

INSTRUCTIONS = (
    "Tools for a Cloudera cluster: Impala SQL, Ranger policies and audits, Atlas catalog. "
    "Every call runs as the authenticated user, so results reflect that user's Ranger permissions. "
    "Before writing SQL for a business question, call atlas_get_ontology and derive the SQL from its term "
    "definitions (formulas, inclusions, exclusions, base dates, rules, period expressions). "
    "A permission error means the user is not authorized; do not retry with different wording."
)
SEARCH_INSTRUCTIONS = (
    " The semantic_search tools read documents in Semantic Search (OpenSearch) indices, also as the user. "
    "Call semantic_search_describe_index before writing a query, to learn the text fields and the vector fields."
)


READY_CHECK_SECONDS = 30


class Built(NamedTuple):
    app: object                       # the ASGI application: sign-in in front of the MCP endpoint
    tools: list[str]
    kerberos: KerberosIdentity | None
    authenticator: Authenticator
    impala: Impala | None = None
    http: ClusterHttp | None = None


def build(settings: Settings, checking: bool = False) -> Built:
    # A check keeps its ticket apart, so that running one beside a live server does not take the server's ticket away.
    try:
        kerberos = KerberosIdentity(settings, ".check" if checking else "") if settings.backend_auth == "kerberos" else None
    except OSError as exc:      # without KRB_CCACHE the ticket goes under the account's home, and that folder could not be made
        place = os.path.join(os.path.expanduser("~"), ".cloudera-mcp")      # as KerberosIdentity names it
        raise ValueError(f"KRB_CCACHE is not set, and the folder the ticket goes to without it cannot be made "
                         f"({exc.strerror or exc}): {place}") from None
    impala = Impala(settings, kerberos) if settings.impala_hosts else None
    http = ClusterHttp(settings, kerberos) if (settings.ranger_url or settings.atlas_url) else None
    search = SemanticSearch(settings) if settings.semantic_search else None

    # Requests are authenticated by credential, not by origin. A site that also wants the Host header checked names
    # the hosts this server answers to (MCP_ALLOWED_HOSTS); without them the SDK's check is off.
    instructions = INSTRUCTIONS + (SEARCH_INSTRUCTIONS if settings.semantic_search else "")
    hosts = TransportSecuritySettings(enable_dns_rebinding_protection=bool(settings.allowed_hosts),
                                      allowed_hosts=settings.allowed_hosts, allowed_origins=settings.allowed_origins)
    # log_level=None: logging is set up once, in main(), and the library leaves it alone. subscriptions=False: the
    # tools are the same from start to stop, so there is no change for a client to wait for on an open connection.
    mcp = MCPServer("cloudera-mcp", instructions=instructions, version=__version__, log_level=None, subscriptions=False)
    site_policies = policies.load(settings.policy_file)
    log.info("result policies: %s", ", ".join(site_policies.names) or "none")
    try:
        audit = AuditLog(settings, checking)
    except OSError as exc:      # a log folder closed to this account, a folder where the file belongs: said as a setting to put right
        raise ValueError(f"AUDIT_LOG: the file cannot be opened for writing ({exc.strerror or exc}): {settings.audit_log}") from None
    tools = register(mcp, settings, impala, http, site_policies, search, audit).registered
    authenticator = Authenticator(settings)

    def health() -> dict:
        return {"status": "ok", "version": __version__, "caller_auth": settings.caller_auth,
                "backend_auth": settings.backend_auth, "tools": len(tools), "policies": len(site_policies)}

    looked = {"at": 0.0, "missing": ""}

    def missing() -> str:
        """What this server lacks to do its work, for /readyz: empty when it has its own identity for the cluster.
        Anybody can ask, so the ticket is looked at no more than once in READY_CHECK_SECONDS."""
        if kerberos and (not looked["at"] or time.monotonic() - looked["at"] >= READY_CHECK_SECONDS):
            looked["at"] = time.monotonic()
            try:
                kerberos.ensure()   # remembered while the ticket is fresh, so this is cheap until it is due again
                looked["missing"] = ""
            except Exception as exc:
                log.warning("not ready: %s", exc)
                looked["missing"] = "the server's own identity (Kerberos ticket)"
        return looked["missing"]

    # No sessions: any request can be answered by itself (and by any copy of this server). Clients of protocol revision
    # 2026-07-28 ask that way by themselves; the two switches make it so for clients of the earlier revisions as well.
    endpoint = mcp.streamable_http_app(stateless_http=True, json_response=True, transport_security=hosts)
    app = AuthMiddleware(endpoint, settings, authenticator, health, audit, missing)
    return Built(app, tools, kerberos, authenticator, impala, http)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["setup"]:   # the questions that write the settings file; everything below reads it
        from .wizard import main as setup
        return setup(argv[1:])
    parser = argparse.ArgumentParser(prog="cloudera-mcp", description="Multi-user MCP server for Cloudera",
                                     epilog="`cloudera-mcp setup` asks for the settings, tries them against the cluster and writes the file.")
    parser.add_argument("--env-file", default=os.getenv("CLOUDERA_MCP_ENV_FILE", ""), help="file with KEY=VALUE settings")
    parser.add_argument("--check", action="store_true", help="check the settings and ask each service whether it answers, then exit")
    parser.add_argument("--check-user", default="", metavar="USER",
                        help="with --check: ask the services on behalf of this user, to see that they let this server act for one")
    args = parser.parse_args(argv)

    load_env_file(args.env_file)
    settings = Settings()
    logging.basicConfig(level=settings.log_level, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    problems = settings.check()
    if problems:
        for problem in problems:
            log.error("configuration: %s", problem)
        return 2
    for note in settings.warnings():
        log.warning(note)

    checking = bool(args.check or args.check_user)
    try:
        built = build(settings, checking)
    except ValueError as exc:   # a setting that only shows as wrong once the tools are known
        log.error("configuration: %s", exc)
        return 2
    app, tools, kerberos, authenticator = built[:4]
    if checking:
        logging.getLogger("impala").setLevel(logging.CRITICAL)   # its traceback for a coordinator that is down; the report says it in a line
        found = diagnose.run(settings, kerberos, authenticator, built.impala, built.http, args.check_user)
        print(diagnose.report(found))
        print("check passed" if diagnose.passed(found) else "check FAILED")
        if kerberos:
            kerberos.cleanup()
        return 0 if diagnose.passed(found) else 1
    ready = True
    if kerberos:
        try:
            kerberos.ensure()
        except Exception as exc:
            ready = False
            log.error("%s", exc)
    if authenticator.knox:
        try:
            log.info("Knox JWKS ready, key ids: %s", authenticator.knox.warm())
        except Exception as exc:
            ready = False
            log.error("could not load Knox JWKS: %s", exc)
    if authenticator.oauth:
        try:
            log.info("sign-in server %s: keys ready, key ids: %s", settings.oauth_issuer, authenticator.oauth.warm())
        except Exception as exc:   # asked for again when a token arrives; until then its tokens are refused
            ready = False
            log.error("could not load the sign-in server's keys: %s", exc)
    log.info("cloudera-mcp %s: caller_auth=%s backend_auth=%s impersonate=%s tools=%s", __version__,
             ",".join(settings.caller_auth), settings.backend_auth, settings.impersonate, ",".join(tools))
    if not ready:
        log.error("starting anyway: /readyz answers 503 and the tools fail until the above is put right")

    import uvicorn

    try:
        uvicorn.run(app, host=settings.host, port=settings.port, log_level=settings.log_level.lower(),
                    ssl_certfile=settings.tls_cert or None, ssl_keyfile=settings.tls_key or None, access_log=False)
    finally:
        if kerberos:
            kerberos.cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
