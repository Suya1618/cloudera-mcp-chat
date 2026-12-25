"""Kerberos identity of the server itself (the proxy principal), kept in a private credential cache."""
from __future__ import annotations

import base64
import logging
import os
import subprocess
import threading
import time

log = logging.getLogger("cloudera_mcp.kerberos")


def spnego_token(service: str, host: str) -> str:
    """Return a base64 SPNEGO token for service@host using the current credential cache."""
    import kerberos  # optional dependency: pip install 'cloudera-mcp[kerberos]'

    _, ctx = kerberos.authGSSClientInit(f"{service}@{host}")
    try:
        kerberos.authGSSClientStep(ctx, "")
        return kerberos.authGSSClientResponse(ctx)
    finally:
        try:
            kerberos.authGSSClientClean(ctx)
        except Exception:
            pass


def kerberos_reason(exc: Exception) -> str:
    """What the Kerberos library said, in one line. Its errors come as ((text, code), (text, code)), and the first
    text is often only "Unspecified GSS failure. Minor code may provide more information"."""
    said = [" ".join(part[0].split()) for part in exc.args if isinstance(part, (tuple, list)) and part and isinstance(part[0], str)]
    telling = [text for text in said if "Minor code may provide more information" not in text]
    return "; ".join(telling or said) or " ".join(str(exc).split())


class KerberosIdentity:
    """Obtains and renews a ticket for the proxy principal from its keytab."""

    def __init__(self, settings, cache_suffix: str = ""):
        self.keytab = settings.krb_keytab
        self.principal = settings.krb_principal
        self.renew_seconds = settings.krb_renew_seconds
        self._lock = threading.Lock()
        self._obtained = 0.0
        ccache = settings.krb_ccache
        if not ccache:
            directory = os.path.join(os.path.expanduser("~"), ".cloudera-mcp")
            os.makedirs(directory, mode=0o700, exist_ok=True)
            ccache = os.path.join(directory, f"krb5cc_port{settings.port}")  # stable name: no leftovers after a kill
        self.ccache = ccache + cache_suffix
        ccache = self.ccache
        os.environ["KRB5CCNAME"] = f"FILE:{ccache}"

    def ensure(self, force: bool = False) -> None:
        with self._lock:
            if not force and time.monotonic() - self._obtained < self.renew_seconds:
                return
            result = subprocess.run(["kinit", "-kt", self.keytab, self.principal],
                                    capture_output=True, text=True, timeout=60)
            if result.returncode:
                detail = (result.stderr or result.stdout).strip()
                raise RuntimeError(f"kinit failed for {self.principal} with {self.keytab}: {detail}")
            self._obtained = time.monotonic()
            log.info("kinit ok for %s (cache %s)", self.principal, self.ccache)

    def cleanup(self) -> None:
        try:
            os.remove(self.ccache)
        except OSError:
            pass


def looks_like_ticket_problem(exc: Exception) -> bool:
    text = str(exc).upper()
    return any(word in text for word in ("GSS", "KERBEROS", "TICKET", "CREDENTIAL"))


def basic_header(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
