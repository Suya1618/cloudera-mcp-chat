"""`cloudera-mcp setup`: asks for the settings a site needs, tries each answer against the cluster, and writes the file.

It changes nothing on the cluster. What the cluster still lacks (most often: the server's account is not registered
as a proxy user) is written out as a request for the cluster's administrator, with the names of this site filled in.

The wizard asks about the settings in MANAGED. Every other line of the settings file stays as it was found.
"""
from __future__ import annotations

import argparse
import contextlib
import logging
import os
import re
import socket
import ssl
import stat
import sys
import shutil
import tempfile
import time
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from .. import diagnose
from ..auth.context import USERNAME_RE
from ..errors import AuthError, AuthUnavailable
from ..settings import REMOVED_SETTINGS, RENAMED_SETTINGS, Settings
from . import envfile
from .cluster import KNOX_TOPOLOGIES, PRINCIPAL, Cluster
from .terminal import Terminal
from .texts import LANGUAGES, WRAP, Words, fold, wide

# The settings the wizard asks about, in the order a new file lists them. It sets them, and switches off those that
# do not apply to the answers.
MANAGED = ("MCP_HOST", "MCP_PORT", "MCP_TLS_CERT", "MCP_TLS_KEY", "MCP_PUBLIC_URL", "AUDIT_LOG",
           "CALLER_AUTH", "KNOX_JWKS_URL", "LDAP_URL", "LDAP_USER_DN_PATTERN", "OAUTH_ISSUER", "OAUTH_USER_DOMAINS",
           "BACKEND_AUTH", "KRB_KEYTAB", "KRB_PRINCIPAL", "KRB_CCACHE", "BACKEND_USER", "BACKEND_PASSWORD_FILE", "CA_BUNDLE",
           "IMPALA_HOSTS", "IMPALA_PORT", "RANGER_URL", "ATLAS_URL", "SEMANTIC_SEARCH_URL", "SEMANTIC_SEARCH_TOKEN_URL")
# How the server signs in to the cluster and whom it trusts: part of every question to the cluster.
ALWAYS = ("BACKEND_AUTH", "KRB_KEYTAB", "KRB_PRINCIPAL", "BACKEND_USER", "BACKEND_PASSWORD_FILE", "CA_BUNDLE")
SERVICES = {"impala": ("IMPALA_HOSTS", "IMPALA_PORT"), "ranger": ("RANGER_URL",), "atlas": ("ATLAS_URL",),
            "search": ("SEMANTIC_SEARCH_URL", "SEMANTIC_SEARCH_TOKEN_URL")}
SERVICE_NAMES = {"impala": "Impala", "ranger": "Ranger", "atlas": "Atlas"}      # the services the server signs in to as itself
MODES = ("knox", "ldap", "oauth")
SEARCH_ADDRESSES = {"ldap": ("SEMANTIC_SEARCH_URL", "cdp-proxy-api"), "knox": ("SEMANTIC_SEARCH_TOKEN_URL", "cdp-proxy-token")}
LOCAL = ("", "127.0.0.1", "localhost", "::1")
# What the example file writes where a site's own value goes is never offered as an answer: a value with <...> in it,
# and these three for as long as the file still has a <...> in it (a lab may well have the realm EXAMPLE.COM).
ANGLE = re.compile(r"<[^>]+>")
# What only a site itself can have written: a file that holds one of these is a site's own, and not the example any more.
OWN = ("KNOX_JWKS_URL", "LDAP_URL", "OAUTH_ISSUER", "KRB_PRINCIPAL", "BACKEND_USER", "IMPALA_HOSTS", "RANGER_URL", "ATLAS_URL",
       "SEMANTIC_SEARCH_URL", "SEMANTIC_SEARCH_TOKEN_URL")
EXAMPLE_VALUES = {"KRB_PRINCIPAL": "mcpclient@EXAMPLE.COM", "IMPALA_HOSTS": "impala1.example.com,impala2.example.com",
                  "LDAP_USER_DN_PATTERN": "uid={user},cn=users,cn=accounts,dc=example,dc=com"}
# The paths the example file names. On a new site (nothing of the site's own in the file yet) one of them that is not
# there is passed by without a word. In the standard layout they are also where a site's files are: once the file
# has settings of the site's own, every path in it is the site's.
AWAY = ("reach", "certificate")      # a service that could not be asked: it has not said no
EXAMPLE_PATHS = {"KRB_KEYTAB": "/opt/cloudera-mcp-chat/secrets/mcpclient.keytab", "CA_BUNDLE": "/opt/cloudera-mcp-chat/conf/ca-bundle.pem"}
LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9])?"
HOST = rf"{LABEL}(?:\.{LABEL})*"
ADDRESS = re.compile(rf"^(?:(?P<scheme>[a-z][a-z0-9+.-]*)://)?(?P<host>{HOST})(?::(?P<port>\d{{1,5}}))?(?P<path>/.*)?$", re.I)
DC_FORM = re.compile(r"^dc=[^,=\s]+(\s*,\s*dc=[^,=\s]+)*$", re.I)
KNOX_KEYS = re.compile(r"^https://(?P<address>[^/]+)/gateway/(?P<topology>[^/]+)/knoxtoken/api/v1/jwks\.json$")
IPA_RULE = re.compile(r"^uid=\{user\},cn=users,cn=accounts,(?P<domain>(dc=[^,]+,?)+)$", re.I)
# Where Cloudera Manager's Auto-TLS keeps the certificates every host of the cluster trusts.
AUTO_TLS_CA = "/var/lib/cloudera-scm-agent/agent-cert/cm-auto-global_cacerts.pem"
NEW_FILE = ("# cloudera-mcp settings, written by cloudera-mcp setup.\n"
            "# Every setting the server reads: mcp/deploy/cloudera-mcp.env.example in the repository.\n")
WIDTH = 40      # of the column that says what was asked, as in `cloudera-mcp --check`
# What `cloudera-mcp --check` says when a question went well, and the wizard's own sentence for it: shorter, and in the
# language the person chose. What a service refused with stays in the service's words.
ANSWERS = (
    (re.compile(r"^ticket for (?P<account>\S+)(?: from .+)?$"), "said.ticket"),
    (re.compile(r"^key ids: (?P<keys>.*)$"), "said.keys"),
    (re.compile(r"^(?P<issuer>\S+), key ids: (?P<keys>.*)$"), "said.issuer_keys"),
    (re.compile(r"^(?P<url>\S+) answers$"), "said.answers"),
    (re.compile(r"^answers as the server itself, runs as (?P<who>\S+)(?: \(.*\))?$"), "said.own"),
    (re.compile(r"^answers for \S+, runs as (?P<who>\S+)(?: \(.*\))?$"), "said.for_user"),
    (re.compile(r"^(?P<url>\S+) is there and asks for a credential$"), "said.guarded"),
)
LABELS = {"Knox signing keys": "label.knox_keys", "Sign-in server keys": "label.oauth_keys"}      # what was asked, where it is words


class Request(NamedTuple):
    """Something the cluster's side has to put right: what kind, what was asked, and what answered."""
    kind: str
    what: str
    detail: str


@contextlib.contextmanager
def _as_the_file_says(values: dict[str, str], known: set[str]):
    """The environment a server started from a file with these values reads, whatever this shell has exported."""
    before = dict(os.environ)
    try:
        for name in set(known) | set(values):
            os.environ.pop(name, None)
        os.environ.update(values)      # an empty one too: the server reads `NAME=` as empty, not as the default
        yield
    finally:
        os.environ.clear()
        os.environ.update(before)


def settings_of(values: dict[str, str], known: set[str]) -> Settings:
    """The settings as the server reads them from a file with these values. A password file that cannot be read is
    an error here, as it is to the server: no question is put to the cluster with the empty password left of it."""
    with _as_the_file_says(values, known):
        settings = Settings()
    if unread := getattr(settings.backend_password, "problem", ""):
        raise ValueError(unread)
    return settings


def problems_of(values: dict[str, str], known: set[str]) -> list[str]:
    """Why a server would not start from a file with these values: empty when it would. The settings are checked while
    the file's values are in place, as the check also reads names that are not settings any more."""
    with _as_the_file_says(values, known):
        try:
            return Settings().check()
        except Exception as exc:      # a value that cannot be read at all, such as a port that is not a number
            return [" ".join(str(exc).split())]


def absolute(path: str) -> Path:
    """A path as it was written, made whole. Links are not followed: a link somebody keeps pointing at the file in use
    (a renewed certificate, a rotated keytab) is what belongs in the settings."""
    return Path(os.path.abspath(os.path.expanduser(path)))


def in_the_way(path: Path, folder: bool = False) -> Path | None:
    """What keeps the wizard from writing this file, or None when it can: the nearest thing that exists above it has to
    be a folder this account can write in. A link to nowhere or a file where a folder belongs is in the way.
    With `folder`, the path is a folder the wizard makes when it is not there: one that is there is taken as it is."""
    if folder and os.path.isdir(path):
        return None
    above = path if folder else path.parent
    while not os.path.lexists(above) and above != above.parent:
        above = above.parent
    if os.path.isdir(above) and os.access(above, os.W_OK | os.X_OK):
        return None
    return above


def holds_password(path: str) -> bool:
    """Whether the file holds a password as the server reads it: text, and not empty."""
    try:
        return bool(path) and bool(Path(path).read_text().strip())
    except (OSError, ValueError):
        return False


def there(path, folder: bool = False) -> bool:
    """Whether a file (or a folder) is there for this account. One inside a folder the account may not enter is not
    there for it: asking after it is no error, though pathlib raises one."""
    try:
        return Path(path).is_dir() if folder else Path(path).exists()
    except OSError:
        return False


def readable(path) -> bool:
    """Whether this is a file the account can read."""
    try:
        return Path(path).is_file() and os.access(path, os.R_OK)
    except OSError:
        return False


def located(text: str):
    """The parts of an address as a person wrote it (scheme, host, port, path), or None when it cannot be one."""
    found = ADDRESS.match(text)
    return found if found and (not found["port"] or 0 < int(found["port"]) < 65536) else None


# The host name in the address is not the one the service goes by: its certificate is for another name, or Kerberos
# knows no such service at that name (a client it does not know is another matter: that is the server's own account).
NOT_THE_NAME = re.compile(r"hostname mismatch|ip address mismatch|is not valid for|doesn't match")
# Kerberos knows no service at that name. Said of the realm's own service (krbtgt) it is about the realm, and said by
# kinit it is about the server's ticket: neither is a host name somebody entered.
NO_SUCH_SERVICE = re.compile(r"\bserver (?:(?!krbtgt/)\S+ )?not found in (?:the )?kerberos database")
NOT_TRUSTED = re.compile(r"certificate[ _]verify[ _]failed|unable to get local issuer|self[- ]signed certificate|certificate has expired|"
                         r"unknown ca\b")
NOT_REACHED = ("could not reach", "connection refused", "timed out", "did not answer", "not known", "no route", "unreachable",
               "getaddrinfo", "could not connect", "unavailable", "connection reset", "connection aborted", "nodename nor servname")
NOT_ITSELF = re.compile(r"kinit|kerberos|\bgss|\bticket|keytab|unauthorized|(?<!\d)401(?!\d)")


def reason(detail: str) -> str:
    """Which kind of trouble a refusal reads like, for the advice that goes with it.

    An HTTP status comes first: an answer with one was reached, over TLS that worked. Then a host name that is not the
    service's own, which a certificate or Kerberos says in words of its own, and then a certificate that is not
    trusted. Any other TLS trouble is most often a port that does not speak TLS, which is the address again."""
    said = detail.lower()
    if status := re.search(r"\bhttp(?: error| code| status)? (\d{3})\b", said):
        return {"401": "identity", "404": "absent"}.get(status[1], "other")
    if NOT_THE_NAME.search(said) or (NO_SUCH_SERVICE.search(said) and "kinit" not in said):
        return "name"
    if NOT_TRUSTED.search(said):
        return "certificate"
    if re.search(r"\bssl\b|\btls\b|\[ssl:", said) or any(word in said for word in NOT_REACHED):
        return "reach"
    return "identity" if NOT_ITSELF.search(said) else "other"


def columns(values: dict[str, str]) -> int:
    """How wide the column of what was asked is for these settings: as wide as the longest of the services' addresses."""
    asked = [f"Impala {host.strip()}:{values.get('IMPALA_PORT') or 28000}" for host in values.get("IMPALA_HOSTS", "").split(",") if host.strip()]
    for name, service in (("RANGER_URL", "Ranger"), ("ATLAS_URL", "Atlas"), ("SEMANTIC_SEARCH_URL", "Semantic Search"),
                          ("SEMANTIC_SEARCH_TOKEN_URL", "Semantic Search")):
        if values.get(name):
            asked.append(f"{service} {values[name].split('//')[-1].split('/')[0]}")
    return max([WIDTH, *map(wide, asked)])


def host_name() -> str:
    """This machine's name as other machines write it, where the system knows one."""
    name = socket.getfqdn()
    return socket.gethostname() if name.endswith(".arpa") or name.startswith("localhost") else name


def pair_problem(certificate: str, key: str) -> str:
    """Why a certificate and a key cannot serve together, or nothing when they can."""
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(certificate, key, password=lambda: "")
    except (ssl.SSLError, OSError, ValueError) as exc:
        return " ".join(str(exc).split())
    return ""


def certificates_in(bundle: str) -> int:
    """How many certificates the TLS library loads from a bundle, as every check after this loads it. Raises what the
    library says when it cannot."""
    return ssl.create_default_context(cafile=bundle).cert_store_stats()["x509"]


def _by_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


def private(path: Path, text: str, others: bool = True) -> None:
    """A file written whole or not at all. A new file is its owner's only. One that takes the place of a file keeps
    that file's mode, group and (run by root) owner, so that whoever could read it still can: the account the server
    runs as may well read its settings through the group. `others=False` takes away what everybody else could do
    with the file, for one that holds a password.

    It is written under a new name of its own beside the place and then moved there. So a link somebody left at the
    place, or at a name this could be guessed to use, is replaced and never written through."""
    path.parent.mkdir(parents=True, exist_ok=True)
    before = os.lstat(path) if os.path.lexists(path) else None
    replaced = before if before and stat.S_ISREG(before.st_mode) else None
    handle, partial = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")      # new, and its owner's only
    try:
        with os.fdopen(handle, "w") as out:
            out.write(text)
            if replaced:
                with contextlib.suppress(OSError):      # the group: only root, or a member of it, can give it
                    os.fchown(out.fileno(), replaced.st_uid if _by_root() else -1, replaced.st_gid)
                os.fchmod(out.fileno(), stat.S_IMODE(replaced.st_mode) & (0o777 if others else 0o770))
        os.replace(partial, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(partial)
        raise


def owner_to_work_as(path: Path, by_root: bool | None = None):
    """Run by root on a settings file that another account owns, the wizard works as that account (None otherwise).

    The file and what it names are that account's word: a policy file with code in it, a KRB5_CONFIG, a password
    file to read and send. Followed with root's rights, each is a way for that account to act as root. As the
    account itself, the wizard also sees what the server will see: whether the keytab and the other files can be
    read. A file that is not there yet is its folder's owner's."""
    if not (_by_root() if by_root is None else by_root):
        return None
    place = path
    while not there(place) and place != place.parent:
        place = place.parent
    owner = os.stat(place)
    return owner if owner.st_uid != 0 else None


def work_as(owner) -> str:
    """Gives up root for the account that owns the settings file, with its own groups. Returns the account's name."""
    import pwd      # here: not on every system this can be imported on
    try:
        account = pwd.getpwuid(owner.st_uid)
        name, group = account.pw_name, account.pw_gid
        os.initgroups(name, group)
        os.environ.update(HOME=account.pw_dir, USER=name, LOGNAME=name)      # as the account finds them, not as root left them
    except KeyError:      # an owner the system has no name for
        name, group = str(owner.st_uid), owner.st_gid
        os.setgroups([group])
    os.setgid(group)
    os.setuid(owner.st_uid)
    return name


class Wizard:
    def __init__(self, terminal: Terminal, words: Words, cluster: Cluster, path: Path):
        self.t, self.words, self.cluster, self.path = terminal, words, cluster, path
        standard = (path.parent.name, path.parent.parent.name) == ("mcp", "conf")
        self.home = path.parent.parent.parent if standard else None      # the folder that holds conf/, secrets/, log/, run/
        self.base = path.read_text() if path.is_file() else ""
        self.known = envfile.names(self.base) | set(MANAGED) | {"BACKEND_PASSWORD"} | set(RENAMED_SETTINGS) | set(REMOVED_SETTINGS)
        existing = envfile.values(self.base)
        self.kept = {name: value for name, value in existing.items() if name not in MANAGED}   # not asked about: carried as they are
        asked = {name: value for name, value in existing.items() if name in MANAGED}
        example = any(ANGLE.search(value) for value in asked.values())      # still the example file, at least in part
        self.had = {name: value for name, value in asked.items()
                    if not ANGLE.search(value) and not (example and EXAMPLE_VALUES.get(name) == value)}
        # A new site: the file is the example, with nothing of the site's own to compare the answers with. A file
        # somebody filled in by hand and left one <...> in is a site in use, and is shown what changes.
        self.fresh = not any(self.had.get(name) for name in OWN)
        if "BACKEND_AUTH" in self.had:
            self.had["BACKEND_AUTH"] = self.had["BACKEND_AUTH"].strip().lower()      # as the server takes it: BASIC is basic
        self.values = dict(self.had)
        try:      # now, and not in the middle of the questions
            self.acting = settings_of(self.kept, self.known).impersonate      # whether the server acts for users at all
        except (ValueError, OSError) as exc:
            raise ValueError(words("file.unreadable_value", path=path, detail=" ".join(str(exc).split()))) from None
        self.password = ""       # of BACKEND_AUTH=basic: held here until its file is written
        # Whether the server's own sign-in was taken: None until it was tried, False once it was refused. A refused
        # sign-in is not sent again, as failed sign-ins lock an account where the directory counts them.
        self.account_taken: bool | None = None
        self.refusal: tuple[str, str] | None = None      # what refused it, and with which words
        self.check_user = ""     # the user the delegation is tried with
        self.knox = ""           # Knox's host:port, once it has been asked for
        self.wrote = False       # whether the settings file has been written in this run
        self.width = WIDTH       # of the column that says what was asked
        self.unanswered: set[str] = set()   # settings of services that did not answer and were kept as they are

    @property
    def basic(self) -> bool:
        return self.values.get("BACKEND_AUTH") == "basic"

    # ── asking ──────────────────────────────────────────────────────────────────────────────
    def step(self, number: int, key: str) -> None:
        self.t.write("")
        self.t.write(f"[{number}/8] {self.words(key)}")

    def needed(self, key: str, default: str = "", **fill) -> str:
        while True:
            answer = self.t.ask(key, default, **fill)
            if answer:
                return answer
            self.t.say("needed")

    def file(self, key: str, default: str = "", optional: bool = False) -> str:
        """The path of a file that is there and can be read, as it was written. A file the site's own settings name
        and this account cannot read stays the answer offered, and is said: Enter then does not switch it off."""
        if default and not readable(default):
            if default in self.had.values():
                self.t.say("file.named_unreadable", path=default)
            else:
                default = ""
        while True:
            answer = self.t.ask(key, default)
            if not answer and optional:
                return ""
            if answer and readable(absolute(answer)):
                return str(absolute(answer))
            self.t.say("file.missing" if answer else "needed", path=answer)

    def port(self, key: str, default: str) -> str:
        while True:
            answer = self.needed(key, default)
            if answer.isdigit() and 0 < int(answer) < 65536:
                return answer
            self.t.say("number.invalid")

    def address(self, key: str, default: str, port: int) -> str:
        """host:port, from a host name, host:port, or an address somebody pasted whole (its scheme then says the port)."""
        while True:
            found = located(self.needed(key, default))
            if found:
                usual = {"https": 443, "http": 80}.get((found["scheme"] or "").lower(), port)
                return f"{found['host']}:{found['port'] or usual}"
            self.t.say("address.invalid")

    def url(self, key: str, default: str, port: int, scheme: str = "https") -> str:
        """An address to write in the settings. A host name alone gets the service's usual scheme and port. An address
        written with its scheme stays as it is written: without a port it means the scheme's own, not the service's."""
        while True:
            found = located(self.needed(key, default).rstrip("/"))
            if found and found["scheme"]:
                return f"{found['scheme'].lower()}://{found['host']}" + (f":{found['port']}" if found["port"] else "") + (found["path"] or "")
            if found:
                return f"{scheme}://{found['host']}:{found['port'] or port}{found['path'] or ''}"
            self.t.say("address.invalid")

    def typed_password(self) -> None:
        """The service account's password, typed now. It is held until its file is written at the end."""
        place = str((self.home / "secrets" if self.home else self.path.parent) / "backend-password")
        self.room(place)      # before the password is typed, not after every question
        self.password = ""
        while not self.password:
            self.password = self.t.secret("backend.password")
        self.account_taken, self.refusal = None, None      # not tried yet
        self.values["BACKEND_PASSWORD_FILE"] = place

    def room(self, path: str, folder: bool = False) -> None:
        """Says so now when the wizard cannot put in place what it writes at the end, and waits for that to be put
        right: found only at the end, it would cost every answer. The wizard writes the password file. Of the audit
        log and the ticket file it only makes the folder (`folder`) when that is not there: whether the server can
        write in a folder that is there is not the wizard's to say."""
        target = absolute(path).parent if folder else absolute(path)
        while (blocked := in_the_way(target, folder)) is not None:
            self.t.say("write.no_room", folder=blocked, path=path)
            if not self.t.yes("write.no_room_again", True):
                raise OSError(self.words("write.no_room_stop", folder=blocked))

    # ── trying an answer against the cluster ────────────────────────────────────────────────
    def settings(self, *names: str, **more: str) -> Settings:
        """The settings for one question to the cluster: what the file carries, how the server signs in, and the
        settings named."""
        chosen = {**self.kept, **{name: self.values[name] for name in ALWAYS + names if name in self.values}, **more}
        if self.password:
            chosen.pop("BACKEND_PASSWORD_FILE", None)
            chosen["BACKEND_PASSWORD"] = self.password
        return settings_of(chosen, self.known)

    def itself(self, service: str, settings=None) -> list | None:
        """One of Impala, Ranger and Atlas asked as the server itself. `settings` builds the settings to ask with: the
        answers so far, or what the file holds in the check at the end.

        None when the service was not asked, because the server's own sign-in was refused before. A service account's
        password goes to one address at a time until a service has taken it, so that a wrong one is sent once."""
        settings = settings or self.settings
        names = SERVICES[service]
        if self.account_taken is False:
            return None
        if not self.basic or self.account_taken:
            return self.cluster.services(settings(*names))
        hosts = settings(*names).impala_hosts if service == "impala" else [""]
        found: list = []
        for at, host in enumerate(hosts):
            if self.account_taken:      # the coordinator before took it: the others are asked together
                return found + self.cluster.services(settings(*names, IMPALA_HOSTS=",".join(hosts[at:])))
            one = self.cluster.services(settings(*names, **({"IMPALA_HOSTS": host} if host else {})))
            found += one
            if any(finding.state == diagnose.OK for finding in one):
                self.account_taken = True
            elif refused := [finding for finding in one if finding.state == diagnose.FAILED and reason(finding.detail) == "identity"]:
                self.account_taken, self.refusal = False, (refused[0].what, refused[0].detail)
                break
            elif any(finding.state == diagnose.FAILED and reason(finding.detail) not in ("reach", "certificate", "name") for finding in one):
                break      # it answered, and not with a yes: no other address is sent the password until this one is clear
        return found

    def kind(self, detail: str, own: bool) -> str:
        """The kind of trouble a refusal is, as the advice and the request for it are named. Only a question asked
        with the server's own sign-in can have been refused for that sign-in."""
        kind = reason(detail)
        if kind != "identity":
            return kind
        if not own:
            return "other"
        if not self.basic:
            return "identity"
        # A password one service took is right: a refusal elsewhere is about the account at that service. Only a
        # password nobody took yet is held back after a refusal.
        return "account" if self.account_taken else "password"

    def named(self, what: str) -> str:
        """What was asked, in the person's language where it is words and not the name of a service."""
        return self.words(LABELS[what]) if what in LABELS else what

    def said(self, finding) -> str:
        """What a check found, as the wizard says it: its own sentence where it went well, the service's words where
        it did not."""
        if finding.state == diagnose.OK:
            for pattern, key in ANSWERS:
                if found := pattern.match(finding.detail):
                    parts = found.groupdict()
                    if "keys" in parts:
                        parts["count"] = len([key for key in parts["keys"].split(",") if key.strip()])
                    if "url" in parts:      # of a Knox address, the topology says which of the two it is
                        path = urlsplit(parts["url"]).path.strip("/").split("/")
                        parts["topology"] = path[1] if len(path) > 1 and path[0] == "gateway" else parts["url"]
                    return self.words(key, **parts)
        return finding.detail

    def show(self, found: list, acting: str = "") -> bool:
        """One line for each thing asked. `acting`: the words for "on behalf of this user", when it was asked for one:
        a refusal is then marked as that, since the service's words do not always say it."""
        width = max([self.width, *(wide(self.named(finding.what)) for finding in found)])
        for finding in found:
            what, detail = self.named(finding.what), self.said(finding)
            if acting and finding.state == diagnose.FAILED:
                detail = f"{acting}: {detail}"
            line = f"  {finding.state:<6}  {what}{' ' * (width - wide(what))}  {detail}"
            if wide(line) <= self.words.width:
                self.t.write(line)
                continue
            self.t.write(f"  {finding.state:<6}  {what}")      # a long answer goes under what was asked, folded
            self.t.write(fold(" " * 10 + " ".join(detail.split()), self.words.width))
        return diagnose.passed(found)

    def settled(self, found: list | None, names: tuple[str, ...] = (), own: bool = False) -> bool:
        """True when the answers stand: the cluster took them, or the person keeps them or drops the service.
        `names`: the settings of the service asked about. `own`: it was asked with the server's own sign-in.
        `found` is None when the service was not asked, because that sign-in was refused before."""
        self.unanswered -= set(names)
        if found is None:
            self.t.say("backend.not_sent")
            if not self.basic:      # the keytab was kept as it is in step 1: the addresses stand until the end
                self.unanswered |= set(names)
                return True
            choices = ("password", "keep", "skip")
        elif self.show(found):
            return True
        else:
            for kind in dict.fromkeys(self.kind(finding.detail, own) for finding in found if finding.state == diagnose.FAILED):
                self.t.say(f"advice.{kind}")
            retype = ("password",) if own and self.basic and self.account_taken is False else ()
            choices = retype + ("again", "keep") + (("skip",) if names else ())
        what = self.t.choose("failed.what", [(choice, self.words(f"failed.{choice}")) for choice in choices], choices[0])
        if what == "password":
            self.typed_password()
            return False
        if what == "skip":
            for name in names:
                self.values.pop(name, None)
        elif what == "keep":
            self.unanswered |= set(names)
        return what != "again"

    def account(self) -> str:
        """The server's own account, as the cluster's administrator writes it in a proxy user setting."""
        if self.basic:
            return self.values.get("BACKEND_USER", "")
        return self.values.get("KRB_PRINCIPAL", "").split("@", 1)[0].split("/", 1)[0]

    # ── the steps ───────────────────────────────────────────────────────────────────────────
    def run(self) -> int:
        self.t.say("intro", path=self.path)
        old = [name for name in self.kept if name in RENAMED_SETTINGS or name in REMOVED_SETTINGS]
        if old:
            self.t.say("intro.old_names", names=", ".join(old))
        # The new file is made beside the old one and then takes its place, and the old one is kept there too: without
        # the folder there is nothing to write, and that is said before the questions, not after them.
        folder = in_the_way(self.path)
        writable = folder is None
        if not writable and not self.starts():
            self.t.say("intro.cannot_write", folder=folder)
            return 2
        if self.starts():
            self.t.write("")
            if not writable:
                self.t.say("intro.check_only", folder=folder)
            if not writable or self.t.choose("again.what", [(what, self.words(f"again.{what}")) for what in ("check", "ask")], "check") == "check":
                self.t.write("")
                if self.acting and any(self.serves(self.values, service) for service in SERVICE_NAMES):
                    self.t.say("delegation.about", account=self.account())
                    self.user()
                return self.check(self.base)
        if self.values.get("AUDIT_LOG"):      # no question changes it: looked at before the first one
            self.room(self.values["AUDIT_LOG"], folder=True)
        self.t.say("intro.ready")
        self.backend()
        if self.values.get("KRB_CCACHE"):      # the ticket file's, once step 1 has said that there is one
            self.room(self.values["KRB_CCACHE"], folder=True)
        self.trust()
        self.callers()
        self.services()
        self.delegation()
        self.serving()
        self.files()
        text = self.write()
        return self.check(text) if text else 1

    def starts(self) -> bool:
        """Whether the file as it is holds settings a server can start with."""
        return bool(self.had) and not problems_of({**self.kept, **self.had}, self.known)

    def backend(self) -> None:
        t, values = self.t, self.values
        self.step(1, "backend.title")
        kind = t.choose("backend.kind", [(kind, self.words(f"backend.{kind}")) for kind in ("kerberos", "basic")],
                        values.get("BACKEND_AUTH", "kerberos"))
        values["BACKEND_AUTH"] = kind
        if kind == "basic":
            for name in ("KRB_KEYTAB", "KRB_PRINCIPAL", "KRB_CCACHE"):
                values.pop(name, None)
            values["BACKEND_USER"] = self.needed("backend.user", values.get("BACKEND_USER", ""))
            kept = values.get("BACKEND_PASSWORD_FILE", "")
            if kept and not readable(kept):
                t.say("file.named_unreadable", path=kept)
            elif kept and not holds_password(kept):
                t.say("backend.no_password", path=kept)
            if not (holds_password(kept) and t.yes("backend.keep_password", True, path=kept)):
                self.typed_password()
            t.say("backend.password_later")      # there is no service to try it at yet
            return
        for name in ("BACKEND_USER", "BACKEND_PASSWORD_FILE"):
            values.pop(name, None)
        while True:
            values["KRB_KEYTAB"] = self.file("backend.keytab", self.keytab())
            values["KRB_PRINCIPAL"] = self.principal(values["KRB_KEYTAB"])
            t.say("asking")
            found = self.cluster.ticket(self.settings())
            self.account_taken = diagnose.passed(found)
            if self.settled(found, own=True):
                return

    def keytab(self) -> str:
        """The keytab to offer: the one the settings name, or the only one in secrets/. One the site names stays the
        answer offered when it cannot be read (and is said so where it is asked for): only the example's own path is
        passed by."""
        named = self.values.get("KRB_KEYTAB", "")
        if named and (readable(named) or not self.guessed("KRB_KEYTAB")):
            return named
        try:
            found = sorted(path for path in self.home.glob("secrets/*.keytab") if readable(path)) if self.home else []
        except OSError:      # a secrets/ this account may not look into
            found = []
        return str(found[0]) if len(found) == 1 else ""

    def guessed(self, name: str) -> bool:
        """Whether the path the file names here is the example's own, on a new site."""
        return self.fresh and self.values.get(name) == EXAMPLE_PATHS[name]

    def principal(self, keytab: str) -> str:
        found = self.cluster.principals(keytab)
        before = self.values.get("KRB_PRINCIPAL", "")
        if len(found) == 1:
            self.t.say("backend.principal_found", principal=found[0])
            return found[0]
        if found:
            return self.t.choose("backend.principal_pick", [(name, name) for name in found], before if before in found else found[0])
        self.t.say("backend.principal_unread")
        while True:
            answer = self.needed("backend.principal", before)
            if PRINCIPAL.match(answer):
                return answer
            self.t.say("backend.principal_invalid")

    def trust(self) -> None:
        t, values = self.t, self.values
        self.step(2, "trust.title")
        t.say("trust.about")
        named = values.get("CA_BUNDLE", "")
        if named and (readable(named) or not self.guessed("CA_BUNDLE")):
            default = named      # what the settings name. Gone or closed, it is said and stays: Enter asks again
            if not readable(named):
                t.say("file.named_unreadable", path=named)
        elif self.fresh:      # a new site: the first of the usual places that has a file
            usual = [str(self.home / "conf" / "ca-bundle.pem") if self.home else "", AUTO_TLS_CA]
            default = next((place for place in usual if place and readable(place)), "")
        else:      # a site in use that named no bundle uses the system's certificates: that is offered again, not a file found here
            default = ""
        while True:
            answer = t.ask("trust.bundle", default)
            if not answer:
                values.pop("CA_BUNDLE", None)
                t.say("trust.system")
                return
            path = absolute(answer)
            if not readable(path):
                t.say("file.missing", path=answer)
                continue
            try:
                count = certificates_in(str(path))
            except (ssl.SSLError, OSError, ValueError) as exc:
                t.say("trust.unreadable", detail=" ".join(str(exc).split()))
                continue
            values["CA_BUNDLE"] = str(path)
            t.say("trust.count", count=count)
            return

    def callers(self) -> None:
        t, values = self.t, self.values
        self.step(3, "callers.title")
        before = [mode for mode in values.get("CALLER_AUTH", "").replace(" ", "").lower().split(",") if mode in MODES]
        modes = t.choose_many("callers.kinds", [(mode, self.words(f"callers.{mode}")) for mode in MODES], before or ["knox", "ldap"])
        values["CALLER_AUTH"] = ",".join(modes)
        for mode, names, ask in (("knox", ("KNOX_JWKS_URL",), self.knox_keys), ("ldap", ("LDAP_URL", "LDAP_USER_DN_PATTERN"), self.directory),
                                 ("oauth", ("OAUTH_ISSUER", "OAUTH_USER_DOMAINS"), self.sign_in_server)):
            if mode in modes:
                ask()
            else:
                for name in names:
                    values.pop(name, None)

    def knox_keys(self) -> None:
        t, values = self.t, self.values
        if self.kept.get("KNOX_JWKS_FILE"):          # for a server that cannot reach Knox: somebody set it by hand
            values.pop("KNOX_JWKS_URL", None)
            t.say("knox.file_kept", path=self.kept["KNOX_JWKS_FILE"])
            return

        def answers() -> bool:
            t.say("asking")
            return self.settled(self.cluster.callers(self.settings("KNOX_JWKS_URL", CALLER_AUTH="knox")))

        current = values.get("KNOX_JWKS_URL", "")
        if current and not KNOX_KEYS.match(current) and t.yes("knox.keep", True, url=current) and answers():
            return      # an address of another shape than the wizard makes: somebody wrote it out, and it stays
        while True:
            was = KNOX_KEYS.match(values.get("KNOX_JWKS_URL", ""))
            offered = was["address"] if was else self.knox
            if was and (parts := located(offered)) and not parts["port"]:
                offered += ":443"      # written without a port it is https's own, and Enter keeps that: only a host typed alone gets Knox's usual port
            self.knox = self.address("knox.address", offered, 8443)
            found = self.cluster.knox_topologies(self.knox, values.get("CA_BUNDLE", ""))
            names = list(found or {})
            if names:
                t.say("knox.found", names=", ".join(names))
                if len(names) > 1 and all(found[name] for name in names):      # which one, then: any, when their keys are the same
                    t.say("knox.same_keys" if len(set(found.values())) == 1 else "knox.differ")
            elif found is not None:      # Knox answered, and has none of them: an address that did not answer says nothing of the names
                t.say("knox.none_found", names=", ".join(KNOX_TOPOLOGIES))
            topology = self.needed("knox.topology", (was["topology"] if was else "") or (names[0] if names else ""))
            address = was["address"] if was and self.knox == offered else self.knox      # not changed: as the file writes it
            values["KNOX_JWKS_URL"] = f"https://{address}/gateway/{topology}/knoxtoken/api/v1/jwks.json"
            t.write(f"  KNOX_JWKS_URL={values['KNOX_JWKS_URL']}")
            if answers():
                return

    def directory(self) -> None:
        t, values = self.t, self.values
        while True:
            values["LDAP_URL"] = self.url("ldap.url", values.get("LDAP_URL", ""), 636, "ldaps")
            if values["LDAP_URL"].startswith("ldap://"):
                t.say("ldap.clear_text")
            rule = values.get("LDAP_USER_DN_PATTERN", "")
            ipa = IPA_RULE.match(rule)
            kind = t.choose("ldap.kind", [(kind, self.words(f"ldap.{kind}")) for kind in ("freeipa", "other")],
                            "other" if rule and not ipa else "freeipa")
            if kind == "freeipa":
                before = ".".join(part.split("=", 1)[1] for part in ipa["domain"].split(",") if part) if ipa else ""
                domain = self.domain(before or values.get("KRB_PRINCIPAL", "").partition("@")[2].lower())
                rule = "uid={user},cn=users,cn=accounts," + ",".join(f"dc={part}" for part in domain.split("."))
            else:
                rule = self.needed("ldap.pattern", "" if ipa else rule)
                while "{user}" not in rule:
                    t.say("ldap.pattern_invalid")
                    rule = self.needed("ldap.pattern", "")
            values["LDAP_USER_DN_PATTERN"] = rule
            t.write(f"  LDAP_USER_DN_PATTERN={rule}")
            settings = self.settings("LDAP_URL", "LDAP_USER_DN_PATTERN", CALLER_AUTH="ldap")
            t.say("asking")
            found = self.cluster.callers(settings)
            if not self.settled(found):
                continue
            if not diagnose.passed(found) or self.sign_in(settings):      # a directory that did not answer is not asked to sign anybody in
                return

    def domain(self, default: str) -> str:
        """The directory's domain as names with dots between them. One written the directory's own way
        (dc=corp,dc=test) is read as that."""
        while True:
            answer = self.needed("ldap.domain", default).strip().strip(".")
            if DC_FORM.match(answer):
                answer = ".".join(part.split("=", 1)[1].strip() for part in answer.split(","))
            if re.fullmatch(HOST, answer):
                return answer
            self.t.say("ldap.domain_invalid")

    def sign_in(self, settings: Settings) -> bool:
        """One sign-in at the directory, when the person offers an account. False to ask for the rule again."""
        t = self.t
        t.say("ldap.try_about")
        user = t.ask("ldap.try_user")
        password = t.secret("ldap.try_password", user=user) if user else ""
        if not password:
            t.say("ldap.try_skipped")
            return True
        try:
            self.cluster.sign_in(settings, user, password)      # once: a refused password is never sent again
        except AuthUnavailable as exc:
            t.say("ldap.try_unavailable", detail=" ".join(str(exc).split()))
        except AuthError as exc:
            t.say("ldap.try_refused", detail=" ".join(str(exc).split()))
            return t.choose("ldap.try_what", [(what, self.words(f"ldap.try_{what}")) for what in ("again", "keep")], "again") == "keep"
        else:
            t.say("ldap.try_ok", user=user)
            self.check_user = self.check_user or user
        return True

    def sign_in_server(self) -> None:
        """The sign-in server. This server's own address, which its tokens are issued for, is asked for in step 6:
        it has the port in it, and the port is asked for there."""
        t, values = self.t, self.values
        while True:
            issuer = self.needed("oauth.issuer", values.get("OAUTH_ISSUER", ""))
            if not issuer.startswith("https://"):
                t.say("oauth.issuer_invalid")
                continue
            values["OAUTH_ISSUER"] = issuer
            if domains := t.ask("oauth.domains", values.get("OAUTH_USER_DOMAINS", "")):
                values["OAUTH_USER_DOMAINS"] = domains
            else:
                values.pop("OAUTH_USER_DOMAINS", None)
            t.say("asking")
            if self.settled(self.cluster.callers(self.settings("OAUTH_ISSUER", "OAUTH_USER_DOMAINS", CALLER_AUTH="oauth"))):
                break
        t.say("oauth.more", doc=self.words.doc("authentication.md"))

    def services(self) -> None:
        t, values = self.t, self.values
        self.step(4, "services.title")
        fresh = not self.serves(values)
        while True:
            if t.yes("services.impala.use", fresh or bool(values.get("IMPALA_HOSTS"))):
                self.impala()
            else:
                for name in SERVICES["impala"]:
                    values.pop(name, None)
            for service, name, port in (("ranger", "RANGER_URL", 6182), ("atlas", "ATLAS_URL", 31443)):
                if t.yes(f"services.{service}.use", fresh or bool(values.get(name))):
                    while True:
                        values[name] = self.url(f"services.{service}.url", values.get(name, ""), port)
                        if self.basic and not values[name].startswith("https://"):
                            t.say("services.clear_text", url=values[name])
                            if not t.yes("services.clear_text_use", False):
                                continue
                        t.say("asking")
                        if self.settled(self.itself(service), (name,), own=True):
                            break
                else:
                    values.pop(name, None)
            self.search()
            if self.serves(values):
                return
            t.say("services.none")

    @staticmethod
    def serves(values: dict[str, str], service: str = "") -> bool:
        """Whether these values switch a service on (any of them, or the one named). A port alone does not."""
        return any(values.get(name) for which, names in SERVICES.items() if service in ("", which) for name in names if name != "IMPALA_PORT")

    def impala(self) -> None:
        t, values = self.t, self.values
        while True:
            hosts = [host for host in self.needed("services.impala.hosts", values.get("IMPALA_HOSTS", "")).replace(" ", ",").split(",") if host]
            if not all(re.fullmatch(HOST, host) for host in hosts):
                t.say("services.impala.hosts_only")
                continue
            values["IMPALA_HOSTS"] = ",".join(hosts)
            values["IMPALA_PORT"] = self.port("services.impala.port", values.get("IMPALA_PORT", "28000"))
            t.say("asking")
            if self.settled(self.itself("impala"), SERVICES["impala"], own=True):
                return

    def search(self) -> None:
        """Semantic Search is reached through Knox with the caller's own sign-in: one address for each kind of sign-in."""
        t, values = self.t, self.values
        modes = [mode for mode in SEARCH_ADDRESSES if mode in values["CALLER_AUTH"].split(",")]
        names = tuple(name for name, _ in SEARCH_ADDRESSES.values())
        if not modes or not t.yes("services.search.use", any(values.get(name) for name in names)):
            for name in names:
                values.pop(name, None)
            return
        t.say("services.search.note", doc=self.words.doc("semantic-search.md"))
        while True:
            if not self.knox and not all(values.get(SEARCH_ADDRESSES[mode][0]) for mode in modes):
                self.knox = self.address("knox.address", "", 8443)
            for mode, (name, topology) in SEARCH_ADDRESSES.items():
                if mode in modes:
                    offered = values.get(name, "") or f"https://{self.knox}/gateway/{topology}/opensearch"
                    while not (address := self.url(f"services.search.{mode}", offered, 8443)).startswith("https://"):
                        t.say("services.search.https")      # the server does not start with another: the caller's sign-in goes there
                    values[name] = address
                else:
                    values.pop(name, None)
            t.say("asking")
            if self.settled(self.cluster.services(self.settings(*names, "CALLER_AUTH")), names):      # asked without a sign-in
                return

    def delegation(self) -> None:
        t, values = self.t, self.values
        self.step(5, "delegation.title")
        # a service that did not answer the server itself says nothing about acting for a user: it is left to the end
        used = [service for service in SERVICE_NAMES if self.serves(values, service) and not self.unanswered & set(SERVICES[service])]
        if not used:
            t.say("delegation.nothing")
            return
        if not self.acting:
            t.say("delegation.off")
            return
        t.say("delegation.about", account=self.account())
        if not self.user():
            return
        t.say("asking")
        refused, away = [], []
        for service in used:
            found = self.cluster.services(self.settings(*SERVICES[service]), self.check_user)
            if not self.show(found, self.words("check.for_user", user=self.check_user)):
                # a service that stopped answering has not said no: only a refusal is about acting for a user
                gone = all(reason(finding.detail) in AWAY for finding in found if finding.state == diagnose.FAILED)
                (away if gone else refused).append(SERVICE_NAMES[service])
        if refused:
            t.say("delegation.refused", services=", ".join(refused))
        if away:
            t.say("delegation.unanswered", services=", ".join(away), user=self.check_user)
        if not refused and not away:
            t.say("delegation.ok", user=self.check_user)

    def user(self) -> str:
        """The user the delegation is tried with, or nothing when the person skips it."""
        while True:
            self.check_user = self.t.ask("delegation.user_offered" if self.check_user else "delegation.user", self.check_user)
            if not self.check_user:
                self.t.say("delegation.skipped")
                return ""
            if USERNAME_RE.match(self.check_user):
                return self.check_user
            self.t.say("delegation.invalid")

    def serving(self) -> None:
        t, values = self.t, self.values
        self.step(6, "serving.title")
        port_before = values.get("MCP_PORT", "")
        values["MCP_PORT"] = self.port("serving.port", port_before or "8770")
        was = values.get("MCP_HOST", "")
        if t.yes("serving.remote", was not in LOCAL):
            values["MCP_HOST"] = was if was not in LOCAL else "0.0.0.0"
            self.certificate()
        else:
            values["MCP_HOST"] = was if was and was in LOCAL else "127.0.0.1"      # ::1 or localhost stays as the file writes it
            t.say("serving.local", host=values["MCP_HOST"])
        if "oauth" in values["CALLER_AUTH"].split(","):
            # The address the sign-in server's tokens are issued for. It is asked for here, where the port is known.
            before = values.get("MCP_PUBLIC_URL", "")
            if port_before != values["MCP_PORT"] and port_before and before.endswith(f":{port_before}"):
                before = before[:-len(port_before)] + values["MCP_PORT"]      # it named the port that was just changed
            values["MCP_PUBLIC_URL"] = self.needed("oauth.public_url", before or f"https://{host_name()}:{values['MCP_PORT']}").rstrip("/")

    def certificate(self) -> None:
        t, values = self.t, self.values
        offered = values.get("MCP_TLS_CERT", "")
        while True:
            offered = certificate = self.file("serving.cert", offered, optional=True)
            if not certificate:
                values.pop("MCP_TLS_CERT", None)
                values.pop("MCP_TLS_KEY", None)
                t.say("serving.no_tls_ldap" if "ldap" in values["CALLER_AUTH"].split(",") else "serving.no_tls")
                return
            key = self.file("serving.key", values.get("MCP_TLS_KEY", ""), optional=True)
            if not key:      # the way out when the key the settings name is gone: back to the certificate, which is offered again
                t.say("serving.key_needed")
                continue
            if problem := pair_problem(certificate, key):
                t.say("serving.pair", detail=problem)
                continue
            values.update(MCP_TLS_CERT=certificate, MCP_TLS_KEY=key)
            return

    def files(self) -> None:
        t, values = self.t, self.values
        self.step(7, "files.title")
        if not self.home:      # what the file names was looked at when the run began
            # Without Kerberos there is no ticket file: step 1 switched off a KRB_CCACHE line that was left in the file.
            t.say("files.no_home" if values["BACKEND_AUTH"] == "kerberos" else "files.no_home_log")
            return
        standard = {"AUDIT_LOG": str(self.home / "log" / "mcp-audit.jsonl")}
        if values["BACKEND_AUTH"] == "kerberos":
            standard["KRB_CCACHE"] = str(self.home / "run" / "krb5cc_mcp")
        unset = {name: place for name, place in standard.items() if not values.get(name)}
        for name in standard:
            if name not in unset:
                t.write(f"  {name}={values[name]}")
        # Offered wherever one is not set, on a site in use as well: a file does not say whether the site left the place
        # out or was never asked (a sign-in changed to Kerberos in this run, a file filled in by hand), and a server
        # without a place for its ticket does not start under the account the manual describes. Step 8 marks them new.
        # The question names what it would set: a server that signs in with a password has no ticket, and a place
        # the file names already is shown above and not asked about.
        question = {("AUDIT_LOG", "KRB_CCACHE"): "files.standard", ("AUDIT_LOG",): "files.standard_log",
                    ("KRB_CCACHE",): "files.standard_ticket"}.get(tuple(unset), "")
        if unset and t.yes(question, True, home=self.home):
            values.update(unset)
            for place in unset.values():      # what the file named before was looked at when the run began
                self.room(place, folder=True)

    def write(self) -> str:
        """Shows what will be written, and writes it when the person says so. The text written, or nothing."""
        t, values = self.t, self.values
        self.step(8, "write.title")
        changes = {name: values.get(name) or None for name in MANAGED}
        text = envfile.rewrite(self.base or NEW_FILE, changes)
        before = envfile.values(self.base)
        t.say("write.list" if self.fresh else "write.list_again")
        for name, value in changes.items():
            if value is not None:      # on a new site every line is new: the marks say something only on a file that was in use
                mark = "" if self.fresh or before.get(name) == value else f"   ({self.words('write.changed' if name in before else 'write.new')})"
                t.write(f"  {name}={value}{mark}")
            elif name in before and not self.fresh:
                t.write(f"  # {name}   ({self.words('write.off')})")
        if self.kept:
            t.say("write.others")
        if self.password:
            t.say("write.password_file", path=values["BACKEND_PASSWORD_FILE"])
        # Said before the file is written, not only after: what the writing itself puts in place (the password file,
        # the folder of the audit log) is taken as there.
        as_written = {name: value for name, value in envfile.values(text).items() if name != "AUDIT_LOG"}
        if self.password:
            as_written.pop("BACKEND_PASSWORD_FILE", None)
            as_written["BACKEND_PASSWORD"] = self.password
        if problems := problems_of(as_written, self.known):
            for problem in problems:
                t.write(f"  configuration: {problem}")
            t.say("write.would_not_start")
        if not t.yes("write.confirm", True, path=self.path):
            t.say("stopped")
            return ""
        # What the settings name is put in place first and the settings file last: a settings file that is there
        # never names a file that is not.
        for name in ("AUDIT_LOG", "KRB_CCACHE"):
            if values.get(name):
                Path(values[name]).parent.mkdir(parents=True, exist_ok=True)
        if self.password:
            private(Path(values["BACKEND_PASSWORD_FILE"]), self.password + "\n", others=False)
        if self.base:
            aside = self.path.with_name(f"{self.path.name}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
            private(aside, self.base)
            t.say("write.backup", path=aside)
        private(self.path, text)
        self.wrote = True
        t.say("write.done", path=self.path)
        return text

    # ── the whole of it once more, and what is left for the cluster's administrator ────────────
    def check(self, text: str) -> int:
        """Asks the cluster everything again with the settings the file now holds, as `cloudera-mcp --check` does.
        0 when all of it answered, 1 when something is left to put right, 2 when the server would not start."""
        t, values = self.t, envfile.values(text)
        self.width = columns(values)      # known before the first line: the services are shown as each of them answers
        t.write("")
        t.say("check.title")
        problems = problems_of(values, self.known)
        if problems:
            for problem in problems:
                t.write(f"  configuration: {problem}")
            t.say("check.would_not_start")
            return 2
        service_settings = {name for names in SERVICES.values() for name in names}
        plain = {name: value for name, value in values.items() if name not in service_settings}

        def with_only(*names: str, **more: str) -> Settings:
            return settings_of({**plain, **{name: values[name] for name in names if name in values}, **more}, self.known)

        def left(found: list, own: bool = False) -> list[Request]:
            return [Request(self.kind(finding.detail, own), self.named(finding.what), finding.detail) for finding in found if finding.state == diagnose.FAILED]

        user = self.check_user if self.acting else ""
        untried: list[str] = []      # what this run could not ask: said, so that passing is not read as more than it is
        ticket = self.cluster.ticket(with_only())
        requests = [Request("identity", finding.what, finding.detail) for finding in ticket if finding.state == diagnose.FAILED]
        self.show(ticket)
        callers = self.cluster.callers(with_only())
        requests += left(callers)
        self.show(callers)
        if not self.basic:
            self.account_taken = diagnose.passed(ticket)      # the keytab was tried just now, whatever it gave before
        if not diagnose.passed(ticket):
            t.say("check.ticket_first")
        else:
            for service, names in SERVICES.items():
                if not self.serves(values, service):
                    continue
                own = service in SERVICE_NAMES
                found = self.itself(service, with_only) if own else self.cluster.services(with_only(*names))
                if found is None:      # the service account's sign-in was refused: it is not sent to this service
                    continue
                requests += left(found, own)
                self.show(found)
                if service == "search" and diagnose.passed(found):      # Knox is there. Signing in takes a user's own credentials: not asked
                    untried.append(self.words("untried.search"))
                answered = {finding.what for finding in found if finding.state == diagnose.OK}
                if not answered or not own or not user:
                    continue
                # for the user, where the service answered the server itself: a refusal now is about acting for a user
                note = f" ({self.words('check.for_user', user=user)})"
                found = [finding for finding in self.cluster.services(with_only(*names), user) if finding.what in answered]
                failed = [finding for finding in found if finding.state == diagnose.FAILED]
                refused = [finding for finding in failed if reason(finding.detail) not in AWAY]      # one that could not be asked has not said no
                requests += [Request(f"delegation.{service}" if refused else reason(finding.detail), finding.what + note, finding.detail) for finding in (refused or failed)[:1]]
                self.show(found, self.words("check.for_user", user=user))
            if self.account_taken is False:
                t.say("backend.not_sent")
                if not any(request.kind == "password" for request in requests):      # refused at a question before, not in this check
                    requests.append(Request("password", *(self.refusal or (values.get("BACKEND_USER", ""), self.words("backend.not_sent").strip()))))
            elif self.acting and not user and any(self.serves(values, service) for service in SERVICE_NAMES):
                untried.insert(0, self.words("untried.impersonation"))
                t.say("check.no_user")
            if self.words("untried.search") in untried:
                t.say("check.no_search")
        t.write("")
        beside = self.path.with_name("cluster-request.txt")
        when = time.strftime("%Y-%m-%d %H:%M")
        if requests:
            read = with_only()
            sheet = self.sheet(requests, read.backend_user if read.backend_auth == "basic" else read.krb_principal, when)
            t.write(sheet)
        else:
            # not "all": acting for a user is what a new cluster most often lacks, and it was not asked
            sheet = fold(self.words("sheet.none_untried" if untried else "sheet.none", when=when, host=host_name(), what="; ".join(untried)), WRAP) + "\n"
            t.say("check.passed_untried" if untried else "check.passed")
        if requests or there(beside):      # a request of an earlier run is not left saying what is no longer so
            try:
                private(beside, sheet)
                t.say("check.sheet" if requests else "check.sheet_cleared", path=beside)
            except OSError as exc:      # the sheet above could not be saved, or the earlier one could not be replaced
                t.say("check.sheet_unsaved" if requests else "check.sheet_stale", path=beside, detail=exc.strerror or " ".join(str(exc).split()))
        command = sys.argv[0] if Path(sys.argv[0]).name == "cloudera-mcp" else "cloudera-mcp"
        t.write("")
        t.say("next.title")
        t.say("next.start", command=command, path=self.path)
        t.say("next.check", command=command, path=self.path)
        t.say("next.docs", doc=self.words.doc("install.md"))
        return 1 if requests else 0

    def sheet(self, requests: list[Request], account: str, when: str) -> str:
        """What the cluster's side has to put right, for its administrator: what was asked, what answered, what to do."""
        words = Words(self.words.language)      # a document for somebody else: its width is not this terminal's
        short = account.split("@", 1)[0].split("/", 1)[0]
        lines = [words("sheet.title", when=when, host=host_name()), words("sheet.account", account=account)]
        for number, request in enumerate(requests, 1):
            todo = words.lines(f"request.{request.kind}.todo", 5, account=short, user=self.check_user)
            lines += ["", f"{number}. {words(f'request.{request.kind}.title')}",
                      f"   {words('sheet.asked')}: {request.what}", fold(f"   {words('sheet.answer')}: {request.detail}", words.width),
                      f"   {words('sheet.todo')}:", *(f"     {line}" for line in todo.splitlines())]
        lines += ["", words("sheet.after", command=f"cloudera-mcp setup --env-file {self.path}")]
        return "\n".join(lines) + "\n"


def default_path() -> Path:
    """The settings file of the standard layout this command was installed into, or else one in this folder."""
    if named := os.getenv("CLOUDERA_MCP_ENV_FILE", ""):
        return absolute(named)
    for home in (Path(sys.prefix).parent, Path.cwd()):
        if there(home / "conf" / "mcp", folder=True):
            return absolute(str(home / "conf" / "mcp" / "cloudera-mcp.env"))
    return absolute("cloudera-mcp.env")


def language(asked: str, read=input, write=print) -> str:
    if asked:
        return asked
    guess = next((value for value in (os.getenv(name, "") for name in ("LC_ALL", "LC_MESSAGES", "LANG")) if value), "")
    ids = list(LANGUAGES)
    default = "ko" if guess.lower().startswith("ko") else "en"
    write("Language / 언어")
    for number, name in enumerate(ids, 1):
        write(f"  {number}) {LANGUAGES[name]}")
    while True:
        answer = read(f"[{ids.index(default) + 1}]: ").strip() or str(ids.index(default) + 1)
        if answer.isdigit() and 1 <= int(answer) <= len(ids):
            return ids[int(answer) - 1]


def main(argv: list[str] | None = None, read=input, read_secret=None, write=print, cluster: Cluster | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cloudera-mcp setup", description="Ask for the settings, try them against the cluster, and write the settings file")
    parser.add_argument("--env-file", default="", help="the settings file to write (default: conf/mcp/cloudera-mcp.env of this installation)")
    parser.add_argument("--lang", default="", choices=list(LANGUAGES), help="the language of the questions (default: asked)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.CRITICAL, stream=sys.stderr)       # what a service answered is shown in a line, not as a log
    cluster = cluster or Cluster()
    words, wizard, environment = Words("en"), None, dict(os.environ)
    try:
        # as wide as the terminal the lines go to, where they go to one: a line the terminal breaks loses its columns
        words = Words(language(args.lang, read, write), shutil.get_terminal_size((WRAP, 24)).columns if write is print else WRAP)
        terminal = Terminal(words, read, *([read_secret] if read_secret else []), write=write)
        path = absolute(args.env_file) if args.env_file else default_path()
        if there(path, folder=True):      # a folder was named, not the file in it
            write(words.lines("path.folder", path=path))
            return 2
        if path.is_symlink():      # writing would put a file in the link's place and leave the file it points to as it was
            write(words("path.link", path=path, target=os.path.realpath(path)))
            return 2
        if owner := owner_to_work_as(path):      # before anything of the file is read
            write(words.lines("root.as_owner", account=work_as(owner)))
        elif _by_root():
            write(words.lines("root.own_file"))
        wizard = Wizard(terminal, words, cluster, path)
        # The other lines of the file reach the server's process as well (a KRB5_CONFIG, a proxy), so they are in
        # place while the cluster is asked: the answers are then those `cloudera-mcp --check` gets with this file.
        os.environ.update(wizard.kept)
        return wizard.run()
    except (EOFError, KeyboardInterrupt):
        write("")
        write(words("stopped_written", path=wizard.path) if wizard and wizard.wrote else words("stopped"))
        return 130
    except (ValueError, OSError) as exc:      # a setting in the file that cannot be read, or a file that cannot be written
        write(f"cloudera-mcp setup: {' '.join(str(exc).split())}")
        if wizard and wizard.wrote:
            write(words("stopped_written", path=wizard.path))
        return 2
    finally:
        cluster.close()
        os.environ.clear()
        os.environ.update(environment)
