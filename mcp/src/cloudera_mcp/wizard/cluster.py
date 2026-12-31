"""What the wizard asks of the machine and of the cluster.

Every question to the cluster is a part of `cloudera-mcp --check` (diagnose.py), asked as soon as the settings for it
are known. Nothing is written to the cluster and no data is read.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import tempfile

import requests

from .. import diagnose
from ..auth.backend import KerberosIdentity
from ..auth.caller import Authenticator
from ..auth.ldap import LdapAuthenticator
from ..clients.impala import Impala
from ..clients.rest import ClusterHttp

# Topologies of a Cloudera cluster's Knox that may hand out its signing keys, in the order they are tried.
KNOX_TOPOLOGIES = ("homepage", "kt-kerberos", "cdp-proxy-token")
PRINCIPAL = re.compile(r"^[^\s@]+@[^\s@]+$")


class _NoCallers:
    knox = ldap = oauth = None


def _asked(what: str, ask) -> list:
    """The lines that say how something went, without the reminders `--check` adds for a person reading all of it.
    Where the question could not even be put together (a bundle that cannot be loaded, a folder that cannot be
    written), that is a line as well: the person can then answer again."""
    try:
        return [finding for finding in ask() if finding.state != diagnose.NOTE]
    except Exception as exc:
        return [diagnose.Finding(diagnose.FAILED, what, diagnose._short(exc))]


class Cluster:
    def __init__(self):
        self._identity: KerberosIdentity | None = None
        self._whose: tuple[str, str] | None = None
        self._folder = ""       # holds the ticket the checks use: made when the first one is needed, removed at the end

    def _kerberos(self, settings) -> KerberosIdentity | None:
        """The server's own ticket for these checks, in a folder of the wizard's own: apart from the ticket of a server
        that is running beside this, and not in a place the person who runs the wizard may be unable to write."""
        if settings.backend_auth != "kerberos":
            return None
        whose = (settings.krb_keytab, settings.krb_principal)
        if whose != self._whose:
            if self._identity:
                self._identity.cleanup()
            self._folder = self._folder or tempfile.mkdtemp(prefix="cloudera-mcp-setup-")      # readable by its owner only
            apart = copy.copy(settings)
            apart.krb_ccache = os.path.join(self._folder, "krb5cc")
            self._identity, self._whose = KerberosIdentity(apart), whose
        return self._identity

    def close(self) -> None:
        if self._identity:
            self._identity.cleanup()
        if self._folder:
            shutil.rmtree(self._folder, ignore_errors=True)
        self._identity = self._whose = None
        self._folder = ""

    def principals(self, keytab: str) -> list[str]:
        """The accounts a keytab holds keys for, as `klist -kt` lists them. Empty when that cannot be asked."""
        try:
            listed = subprocess.run(["klist", "-kt", keytab], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return []
        if listed.returncode:
            return []
        found = [word for line in listed.stdout.splitlines() for word in line.split()[-1:] if PRINCIPAL.match(word)]
        return list(dict.fromkeys(found))

    def ticket(self, settings) -> list:
        return _asked("Kerberos", lambda: diagnose.run(settings, self._kerberos(settings), _NoCallers, None, None))

    def services(self, settings, user: str = "") -> list:
        """The services these settings name, asked as the server itself, or for a user when one is named."""
        def ask():
            kerberos = self._kerberos(settings)
            impala = Impala(settings, kerberos) if settings.impala_hosts else None
            http = ClusterHttp(settings, kerberos) if (settings.ranger_url or settings.atlas_url) else None
            return diagnose.run(settings, None, _NoCallers, impala, http, user)
        return _asked("services", ask)

    def callers(self, settings) -> list:
        """Where the callers' sign-ins are checked: Knox's signing keys, the directory, the sign-in server's keys."""
        return _asked("callers' sign-in", lambda: diagnose.run(settings, None, Authenticator(settings), None, None))

    def sign_in(self, settings, user: str, password: str) -> None:
        """One sign-in at the directory, as the server will do it. Raises what the server would answer with."""
        LdapAuthenticator(settings).verify(user, password)

    def knox_topologies(self, address: str, ca_bundle: str) -> dict[str, frozenset[str]] | None:
        """Which of the usual topologies hand out Knox's signing keys at this address, each with its keys (every key
        written out, so that two are the same only when everything about them is): topologies with the same keys are
        the same to a server that only checks tokens. An empty set: keys that could not be read. None: the address
        could not be asked at all, which says nothing about the topologies."""
        found: dict[str, frozenset[str]] = {}
        for name in KNOX_TOPOLOGIES:
            try:
                answer = requests.get(f"https://{address}/gateway/{name}/knoxtoken/api/v1/jwks.json", timeout=5,
                                      verify=ca_bundle or True, allow_redirects=False)
            except (requests.RequestException, ValueError, OSError):      # ValueError: an address that cannot be one
                return found or None     # the address or the certificate: the question that follows says which
            if answer.status_code == 200 and '"keys"' in answer.text:
                try:
                    keys = json.loads(answer.text)["keys"]
                    found[name] = frozenset(json.dumps(key, sort_keys=True) for key in keys if isinstance(key, dict))
                except (ValueError, TypeError, KeyError):      # keys of a shape of its own: the topology is there all the same
                    found[name] = frozenset()
        return found
