"""`cloudera-mcp --check`: can this server do its work from where it runs?

Each line says what was asked and what answered. Without `--check-user` the services are asked as the server's own
identity, which shows the network, TLS and the server's sign-in. With it they are asked on behalf of that user, which
also shows that the cluster lets this server act for a user (the delegation a new site most often has not set up).
No data is read: each service is only asked who it takes the caller to be. What a check writes is a Kerberos ticket
of its own, kept apart from the server's. A check that runs to its end removes it; one that is cut short leaves it.
Without KRB_CCACHE the ticket is in `~/.cloudera-mcp/` of the account that runs the check: that folder is made, and stays.
"""
from __future__ import annotations

from typing import NamedTuple
from urllib.parse import urlsplit

import requests

from .auth.context import USERNAME_RE
from .clients.rest import cause

OK, FAILED, NOTE = "ok", "FAILED", "note"


class Finding(NamedTuple):
    state: str      # ok, FAILED or note
    what: str
    detail: str


def _short(exc: Exception) -> str:
    """What went wrong, in one line of 300 letters at most. A longer sentence keeps both ends: a library begins with
    the address it asked and ends with the cause."""
    text = " ".join(str(exc).split())
    return text if len(text) <= 300 else f"{text[:140]} ... {text[-155:]}"


def _name(account: str) -> str:
    """mcpclient@EXAMPLE.COM and mcpclient/host@EXAMPLE.COM are the account mcpclient."""
    return (account or "").split("@", 1)[0].split("/", 1)[0]


def run(settings, kerberos, authenticator, impala, http, user: str = "") -> list[Finding]:
    found: list[Finding] = []

    def tried(what: str, ask) -> bool:
        try:
            found.append(Finding(OK, what, ask()))
            return True
        except Exception as exc:
            found.append(Finding(FAILED, what, _short(exc)))
            return False

    if user and not USERNAME_RE.match(user):
        return [Finding(FAILED, "check user", f"{user!r} is not a user name")]
    if user and not settings.impersonate:
        return [Finding(FAILED, "check user", "IMPERSONATE is false: this server does not act for users, so there is nothing to test for one")]

    # ── the server's own identity, and the callers' ──
    identity = True
    if kerberos:
        identity = tried("Kerberos", lambda: (kerberos.ensure(force=True), f"ticket for {kerberos.principal} from {kerberos.keytab}")[1])
    if authenticator.knox:
        tried("Knox signing keys", lambda: "key ids: " + ", ".join(str(key) for key in authenticator.knox.warm()))
    if authenticator.ldap:
        tried("LDAP", lambda: (authenticator.ldap.reach(), f"{settings.ldap_url} answers")[1])
    if authenticator.oauth:
        tried("Sign-in server keys", lambda: f"{settings.oauth_issuer}, key ids: " + ", ".join(str(key) for key in authenticator.oauth.warm()))

    # ── the services, as the server itself or for the named user ──
    acting = f"for {user}" if user else "as the server itself"

    def same(answered: str, service: str) -> str:
        if user and _name(answered) != user:
            raise RuntimeError(f"{service} ran the request as {answered!r}, not as {user}: it does not honour doAs from this server")
        return answered

    if not identity:
        found.append(Finding(NOTE, "services", "not asked: without the Kerberos ticket above every one of them would refuse"))
    else:
        if impala:
            for host in settings.impala_hosts:
                def ask(host=host):
                    who, version = impala.probe(host, user)
                    return f"answers {acting}, runs as {same(who, 'Impala')} ({version})"
                tried(f"Impala {host}:{settings.impala_port}", ask)
        if http and settings.ranger_url:
            tried(f"Ranger {urlsplit(settings.ranger_url).netloc}",
                  lambda: f"answers {acting}, runs as {same((http.probe(settings.ranger_url, 'service/users/profile', user) or {}).get('loginId', ''), 'Ranger')}")
        if http and settings.atlas_url:
            def ask_atlas():
                who = same((http.probe(settings.atlas_url, "api/atlas/admin/session", user) or {}).get("userName", ""), "Atlas")
                version = (http.probe(settings.atlas_url, "api/atlas/admin/version", user) or {}).get("Version", "version unknown")
                return f"answers {acting}, runs as {who} ({version})"
            tried(f"Atlas {urlsplit(settings.atlas_url).netloc}", ask_atlas)

    # ── Semantic Search: only the caller's own credential opens it, so the server can only see that Knox is there ──
    for url in (settings.semantic_search_url, settings.semantic_search_token_url):
        if url:
            tried(f"Semantic Search {urlsplit(url).netloc}", lambda url=url: _knox_route(url, settings))

    if settings.impersonate and not user and (impala or http):
        found.append(Finding(NOTE, "acting for a user", "not tested. Add --check-user <a real user name> to see that Impala, Ranger "
                                                        "and Atlas let this server act for a user (proxy user settings)"))
    if settings.semantic_search:
        found.append(Finding(NOTE, "Semantic Search sign-in", "not tested: it takes a user's own credential. Call "
                                                              "semantic_search_list_indices as a user once the server runs"))
    return found


def _knox_route(url: str, settings) -> str:
    """Knox answers 401 for a service it has and 404 for a topology or service it does not have."""
    try:
        answer = requests.get(url + "/", timeout=settings.http_timeout_seconds, verify=settings.ca_bundle or True, allow_redirects=False)
    except requests.RequestException as exc:
        raise RuntimeError(f"could not reach {url}: {cause(exc)}") from None
    if answer.status_code == 401:
        return f"{url} is there and asks for a credential"
    if answer.status_code == 404:
        raise RuntimeError(f"Knox has no such topology or service: {url} (is OpenSearch in the topology, and Knox restarted since?)")
    if answer.status_code < 300:
        raise RuntimeError(f"{url} answers without a credential (HTTP {answer.status_code}): it is not protected by Knox sign-in")
    raise RuntimeError(f"{url} answers HTTP {answer.status_code} without a credential, where 401 is expected")


def report(found: list[Finding]) -> str:
    width = max((len(finding.what) for finding in found), default=0)
    return "\n".join(f"{finding.state:<6}  {finding.what:<{width}}  {finding.detail}" for finding in found)


def passed(found: list[Finding]) -> bool:
    return not any(finding.state == FAILED for finding in found)
