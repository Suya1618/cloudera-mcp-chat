"""All settings come from environment variables (optionally loaded from an env file)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import policies
from .errors import PolicyError

# Settings of 1.1 that held the result policies. They moved to POLICY_FILE; a server that still has one set does not start.
REMOVED_SETTINGS = ("SMALL_COUNT_USERS", "SMALL_COUNT_MIN", "SMALL_COUNT_SCHEMA_FILE", "RESULT_DISPLAY_MASKS",
                    "RESULT_MASKED_VALUE_PATTERNS", "OWN_CUSTOMER_USERS", "RESULT_COLUMN_MASKS", "RESULT_COLUMN_MASK_USERS")
# Settings that were given another name: old name, and the name to write instead. A server that still has an old one
# set does not start, so that a value a site wrote is never passed over without a word.
RENAMED_SETTINGS = {
    "IMPALA_TIMEOUT": "IMPALA_TIMEOUT_SECONDS", "HTTP_TIMEOUT": "HTTP_TIMEOUT_SECONDS", "LDAP_TIMEOUT": "LDAP_TIMEOUT_SECONDS",
    "AUTH_FAILURE_WINDOW": "AUTH_FAILURE_WINDOW_SECONDS", "SERVICE_USER": "BACKEND_USER", "SERVICE_PASSWORD": "BACKEND_PASSWORD",
    "SERVICE_PASSWORD_FILE": "BACKEND_PASSWORD_FILE", "NOT_IN_NULL_GUARD": "QUERY_NOT_IN_NULL_GUARD",
}


def load_env_file(path: str | None) -> None:
    """Load KEY=VALUE lines into os.environ without overriding variables that are already set."""
    if not path:
        return
    for raw in Path(path).read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), env_value(value))


def env_value(written: str) -> str:
    """What a line sets a name to: the text between quotes, or else the text up to a comment (` # ...`).
    A `#` with no space before it belongs to the value, as in an address that ends in `#top`."""
    value = written.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        if end > 0 and value[end + 1:].lstrip()[:1] in ("", "#"):
            return value[1:end]
    return re.sub(r"(^|\s)#.*$", "", value).rstrip()


def _not_there(name: str, path: str, folder: bool = False) -> str:
    """What to say of a file (or a folder) a setting names when it is not there: nothing when it is. One inside a
    folder this account may not enter is a setting to put right like the others, though pathlib raises for it."""
    try:
        if Path(path).is_dir() if folder else Path(path).is_file():
            return ""
    except OSError as exc:
        return f"{name}: this account cannot look at it ({exc.strerror}): {path}"
    return f"{name}: the folder does not exist: {path}" if folder else f"{name} not found: {path}"


class _Unread(str):
    """The empty value of a secret whose file could not be read, with what to say of it. The file is read once, when
    the settings are made (it may be a pipe); `check()` says what went wrong then."""
    problem = ""


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, "").strip() or default)


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]


def _pairs(name: str) -> dict[str, str]:
    """NAME=key=value,key=value"""
    return {key.strip().upper(): value.strip() for key, _, value in (item.partition("=") for item in _list(name)) if key.strip() and value.strip()}


def _base_url(name: str, *suffixes: str) -> str:
    """A service address without the path this server adds itself, so that either way of writing it works."""
    url = _str(name).rstrip("/")
    for suffix in suffixes:
        if url.endswith(suffix):
            url = url[:-len(suffix)].rstrip("/")
    return url


def _secret(name: str) -> str:
    """Read NAME, or the contents of the file named by NAME_FILE."""
    file_path = _str(f"{name}_FILE")
    if not file_path:
        return os.getenv(name, "")
    unread = _Unread()      # check() says so, with the other settings to put right
    try:
        return Path(file_path).read_text().strip()
    except FileNotFoundError:
        unread.problem = f"{name}_FILE not found: {file_path}"
    except OSError as exc:
        unread.problem = f"{name}_FILE: this account cannot read it ({exc.strerror}): {file_path}"
    except ValueError:
        unread.problem = f"{name}_FILE: it is not a text file: {file_path}"
    return unread


@dataclass
class Settings:
    # Serving
    host: str = field(default_factory=lambda: _str("MCP_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _int("MCP_PORT", 8770))
    tls_cert: str = field(default_factory=lambda: _str("MCP_TLS_CERT"))
    tls_key: str = field(default_factory=lambda: _str("MCP_TLS_KEY"))
    public_url: str = field(default_factory=lambda: _str("MCP_PUBLIC_URL").rstrip("/"))
    log_level: str = field(default_factory=lambda: _str("MCP_LOG_LEVEL", "INFO").upper())
    # One line for every tool call and every rejected sign-in (see audit.py). Empty: the lines go to the server's own log.
    audit_log: str = field(default_factory=lambda: _str("AUDIT_LOG"))
    # Whether a line carries what the caller passed in (the SQL text, the search words). Off: only a fingerprint of the SQL.
    audit_log_arguments: bool = field(default_factory=lambda: _flag("AUDIT_LOG_ARGUMENTS", True))
    # Tools this server does not offer, by name (for example ranger_search_access_audits)
    disabled_tools: list[str] = field(default_factory=lambda: _list("DISABLED_TOOLS"))
    # Tool calls one user may make in a minute; 0 lifts the limit
    rate_limit_per_minute: int = field(default_factory=lambda: _int("RATE_LIMIT_PER_MINUTE", 300))
    # Host names (host or host:port) this server answers to. Empty: any, as callers are told apart by credential.
    allowed_hosts: list[str] = field(default_factory=lambda: _list("MCP_ALLOWED_HOSTS"))
    allowed_origins: list[str] = field(default_factory=lambda: _list("MCP_ALLOWED_ORIGINS"))

    # Caller authentication: any of knox, ldap, oauth (comma separated), or none (development only)
    caller_auth: list[str] = field(default_factory=lambda: [m.lower() for m in _list("CALLER_AUTH")] or ["knox"])
    dev_user: str = field(default_factory=lambda: _str("DEV_USER"))
    allowed_users: list[str] = field(default_factory=lambda: _list("ALLOWED_USERS"))

    knox_jwks_url: str = field(default_factory=lambda: _str("KNOX_JWKS_URL"))
    knox_jwks_file: str = field(default_factory=lambda: _str("KNOX_JWKS_FILE"))
    knox_issuer: str = field(default_factory=lambda: _str("KNOX_ISSUER", "KNOXSSO"))
    knox_audience: str = field(default_factory=lambda: _str("KNOX_AUDIENCE"))
    # How far the clocks of Knox and this server may differ when a token's expiry is checked
    knox_leeway_seconds: int = field(default_factory=lambda: _int("KNOX_LEEWAY_SECONDS", 30))
    knox_token_url: str = field(default_factory=lambda: _str("KNOX_TOKEN_URL"))

    # A standard sign-in server (OAuth 2.1, OpenID Connect) whose tokens this server takes (see auth/oauth.py).
    # The issuer exactly as the server writes it in its tokens and in what it publishes about itself.
    oauth_issuer: str = field(default_factory=lambda: _str("OAUTH_ISSUER"))
    # Where its signing keys are, when they are not to be found from the issuer: an address, or a file
    oauth_jwks_url: str = field(default_factory=lambda: _str("OAUTH_JWKS_URL"))
    oauth_jwks_file: str = field(default_factory=lambda: _str("OAUTH_JWKS_FILE"))
    # Who a token must have been issued for (`aud`). Empty: this server's own address, MCP_PUBLIC_URL + /mcp
    oauth_audience: list[str] = field(default_factory=lambda: _list("OAUTH_AUDIENCE"))
    # Scopes a client is told to ask the sign-in server for
    oauth_scopes: list[str] = field(default_factory=lambda: _list("OAUTH_SCOPES"))
    # The claim that says who a token is for, and how that becomes a cluster user name (see auth/oauth.py, UserNames)
    oauth_user_claim: str = field(default_factory=lambda: _str("OAUTH_USER_CLAIM", "preferred_username"))
    oauth_user_domains: list[str] = field(default_factory=lambda: _list("OAUTH_USER_DOMAINS"))
    oauth_user_map_file: str = field(default_factory=lambda: _str("OAUTH_USER_MAP_FILE"))
    oauth_leeway_seconds: int = field(default_factory=lambda: _int("OAUTH_LEEWAY_SECONDS", 30))

    ldap_url: str = field(default_factory=lambda: _str("LDAP_URL"))
    ldap_user_dn_pattern: str = field(default_factory=lambda: _str("LDAP_USER_DN_PATTERN"))
    ldap_cache_seconds: int = field(default_factory=lambda: _int("LDAP_CACHE_SECONDS", 300))
    ldap_timeout_seconds: int = field(default_factory=lambda: _int("LDAP_TIMEOUT_SECONDS", 10))
    # After this many wrong passwords for one user name within the window, sign-ins under that name are refused
    # until the window has passed, without asking the directory (which would lock the account). 0: no such limit.
    auth_failure_limit: int = field(default_factory=lambda: _int("AUTH_FAILURE_LIMIT", 10))
    auth_failure_window_seconds: int = field(default_factory=lambda: _int("AUTH_FAILURE_WINDOW_SECONDS", 300))
    # attributes of the signed-in account's own directory entry that `whoami` reports, as "name=ldapAttribute" pairs
    # (for example employee_number=employeeNumber). Read once at sign-in, with the account's own bind.
    ldap_profile_attributes: dict = field(default_factory=lambda: dict(p.strip().split("=", 1) for p in _str("LDAP_PROFILE_ATTRIBUTES").split(",") if "=" in p))

    # How the server authenticates to the cluster: kerberos (keytab) or basic (service account)
    backend_auth: str = field(default_factory=lambda: _str("BACKEND_AUTH", "kerberos").lower())
    impersonate: bool = field(default_factory=lambda: _flag("IMPERSONATE", True))
    krb_keytab: str = field(default_factory=lambda: _str("KRB_KEYTAB"))
    krb_principal: str = field(default_factory=lambda: _str("KRB_PRINCIPAL"))
    krb_ccache: str = field(default_factory=lambda: _str("KRB_CCACHE"))
    krb_renew_seconds: int = field(default_factory=lambda: _int("KRB_RENEW_SECONDS", 4 * 3600))
    backend_user: str = field(default_factory=lambda: _str("BACKEND_USER"))
    backend_password: str = field(default_factory=lambda: _secret("BACKEND_PASSWORD"), repr=False)

    # TLS trust for Knox, LDAP, Impala, Ranger, Atlas (a PEM bundle). Empty uses the system store.
    ca_bundle: str = field(default_factory=lambda: _str("CA_BUNDLE"))
    http_timeout_seconds: int = field(default_factory=lambda: _int("HTTP_TIMEOUT_SECONDS", 30))

    # Impala (HiveServer2 over HTTP)
    impala_hosts: list[str] = field(default_factory=lambda: _list("IMPALA_HOSTS"))
    impala_port: int = field(default_factory=lambda: _int("IMPALA_PORT", 28000))
    impala_http_path: str = field(default_factory=lambda: _str("IMPALA_HTTP_PATH", "cliservice"))
    impala_use_ssl: bool = field(default_factory=lambda: _flag("IMPALA_USE_SSL", True))
    impala_krb_service: str = field(default_factory=lambda: _str("IMPALA_KRB_SERVICE", "impala"))
    impala_database: str = field(default_factory=lambda: _str("IMPALA_DATABASE", "default"))
    impala_timeout_seconds: int = field(default_factory=lambda: _int("IMPALA_TIMEOUT_SECONDS", 120))
    # Query options sent with every statement, as NAME=value pairs (for example REQUEST_POOL=analysts,MEM_LIMIT=4g).
    # EXEC_TIME_LIMIT_S is IMPALA_TIMEOUT_SECONDS unless it is set here; 0 lifts the limit.
    impala_query_options: dict = field(default_factory=lambda: _pairs("IMPALA_QUERY_OPTIONS"))
    query_default_limit: int = field(default_factory=lambda: _int("QUERY_DEFAULT_LIMIT", 200))
    query_max_limit: int = field(default_factory=lambda: _int("QUERY_MAX_LIMIT", 5000))
    # A value longer than this is cut, and a result larger than this loses rows from its end; both are said in the result
    query_max_cell_chars: int = field(default_factory=lambda: _int("QUERY_MAX_CELL_CHARS", 10000))
    query_max_result_chars: int = field(default_factory=lambda: _int("QUERY_MAX_RESULT_CHARS", 2000000))

    # Ranger Admin and Atlas base URLs (direct, not through Knox)
    ranger_url: str = field(default_factory=lambda: _base_url("RANGER_URL", "/service"))
    atlas_url: str = field(default_factory=lambda: _base_url("ATLAS_URL", "/api/atlas/v2", "/api/atlas"))
    # Ontology document built from Atlas for NL2SQL (atlas_get_ontology)
    ontology_glossaries: list[str] = field(default_factory=lambda: _list("ONTOLOGY_GLOSSARIES"))  # empty = all
    ontology_table_types: list[str] = field(default_factory=lambda: _list("ONTOLOGY_TABLE_TYPES") or ["iceberg_table", "hive_table"])
    ontology_exclude_tables: list[str] = field(default_factory=lambda: _list("ONTOLOGY_EXCLUDE_TABLES"))
    # Tables carrying one of these Atlas classifications are listed as "do not use" and their columns are left out
    ontology_restricted_classifications: list[str] = field(default_factory=lambda: _list("ONTOLOGY_RESTRICTED_CLASSIFICATIONS"))
    # "table:group_id_col,group_name_col,code_col,name_col,sort_col" in the same database; empty disables
    ontology_code_table: str = field(default_factory=lambda: _str("ONTOLOGY_CODE_TABLE"))
    ontology_cache_seconds: int = field(default_factory=lambda: _int("ONTOLOGY_CACHE_SECONDS", 300))

    # Cloudera Semantic Search (OpenSearch), through Knox with the credential the caller presented (see
    # clients/semantic_search.py). One address per kind of sign-in; both empty leaves the service out.
    semantic_search_url: str = field(default_factory=lambda: _str("SEMANTIC_SEARCH_URL").rstrip("/"))              # takes a password
    semantic_search_token_url: str = field(default_factory=lambda: _str("SEMANTIC_SEARCH_TOKEN_URL").rstrip("/"))  # takes a Knox token
    semantic_search_max_hits: int = field(default_factory=lambda: _int("SEMANTIC_SEARCH_MAX_HITS", 50))
    # Index names (with *) left out of what a wildcard finds. The default is where OpenSearch keeps its own security
    # audit log, one index a day. Set it empty to leave nothing out. This tidies lists; Ranger decides who may read.
    semantic_search_hidden_indices: list[str] = field(default_factory=lambda: [
        item.strip() for item in os.getenv("SEMANTIC_SEARCH_HIDDEN_INDICES", "security-auditlog-*").split(",") if item.strip()])

    # What a site adds to a query beyond Ranger (see policies/): a TOML file that lists its policies. Empty: none.
    policy_file: str = field(default_factory=lambda: _str("POLICY_FILE"))
    # `x NOT IN (SELECT ...)` whose list holds an empty value returns nothing; when on, such a list is checked before the
    # statement runs and its empty values are left out (see sql/not_in.py). Off by default: it changes how a statement runs.
    query_not_in_null_guard: bool = field(default_factory=lambda: _flag("QUERY_NOT_IN_NULL_GUARD", False))
    # Atlas classifications whose names start with one of these are plumbing (for example masking tags) and stay out of the ontology document
    ontology_hidden_classification_prefixes: list[str] = field(default_factory=lambda: _list("ONTOLOGY_HIDDEN_CLASSIFICATION_PREFIXES"))

    @property
    def tls_enabled(self) -> bool:
        return bool(self.tls_cert and self.tls_key)

    @property
    def resource_url(self) -> str:
        """This server's address as clients write it: what a sign-in server's token is issued for."""
        return f"{self.public_url}/mcp"

    @property
    def oauth_audiences(self) -> list[str]:
        return self.oauth_audience or ([self.resource_url] if self.public_url else [])

    @property
    def semantic_search(self) -> bool:
        return bool(self.semantic_search_url or self.semantic_search_token_url)

    def check(self) -> list[str]:
        problems: list[str] = []
        modes = set(self.caller_auth)
        unknown = modes - {"knox", "ldap", "oauth", "none"}
        if unknown:
            problems.append(f"CALLER_AUTH has unknown values: {sorted(unknown)} (use knox, ldap, oauth, none)")
        if "none" in modes:
            if len(modes) > 1:
                problems.append("CALLER_AUTH=none cannot be combined with other modes")
            if not self.dev_user:
                problems.append("CALLER_AUTH=none needs DEV_USER (development only)")
        if "knox" in modes and not (self.knox_jwks_url or self.knox_jwks_file):
            problems.append("CALLER_AUTH=knox needs KNOX_JWKS_URL or KNOX_JWKS_FILE")
        if "ldap" in modes:
            if not self.ldap_url:
                problems.append("CALLER_AUTH=ldap needs LDAP_URL")
            if "{user}" not in self.ldap_user_dn_pattern:
                problems.append("CALLER_AUTH=ldap needs LDAP_USER_DN_PATTERN containing {user}")
        if "oauth" in modes:
            if not self.oauth_issuer:
                problems.append("CALLER_AUTH=oauth needs OAUTH_ISSUER (the sign-in server's issuer address)")
            from .auth.oauth import is_safe_address, load_user_map   # here, not at the top: auth/ reads nothing of the settings

            for name, url in (("OAUTH_ISSUER", self.oauth_issuer), ("OAUTH_JWKS_URL", self.oauth_jwks_url)):
                if url and not is_safe_address(url):
                    problems.append(f"{name} must be an https address")
            if not self.public_url:
                problems.append("CALLER_AUTH=oauth needs MCP_PUBLIC_URL: clients find the sign-in server from it, "
                                "and a token must have been issued for it")
            if self.oauth_jwks_file and (problem := _not_there("OAUTH_JWKS_FILE", self.oauth_jwks_file)):
                problems.append(problem)
            if self.oauth_user_map_file:
                try:
                    load_user_map(self.oauth_user_map_file)
                except ValueError as exc:
                    problems.append(str(exc))
        # A password file that is named and cannot be read stops the server whichever way it signs in, as it always
        # did: a line left over is put right, not passed by.
        if unread := getattr(self.backend_password, "problem", ""):
            problems.append(unread)
        if self.backend_auth == "kerberos":
            if not self.krb_keytab:
                problems.append("BACKEND_AUTH=kerberos needs KRB_KEYTAB")
            elif problem := _not_there("KRB_KEYTAB", self.krb_keytab):
                problems.append(problem)
            if not self.krb_principal:
                problems.append("BACKEND_AUTH=kerberos needs KRB_PRINCIPAL")
        elif self.backend_auth == "basic":
            if not self.backend_user or not (self.backend_password or unread):
                problems.append("BACKEND_AUTH=basic needs BACKEND_USER and BACKEND_PASSWORD (or BACKEND_PASSWORD_FILE)")
        else:
            problems.append("BACKEND_AUTH must be kerberos or basic")
        if bool(self.tls_cert) != bool(self.tls_key):
            problems.append("Set both MCP_TLS_CERT and MCP_TLS_KEY, or neither")
        if self.ca_bundle and (problem := _not_there("CA_BUNDLE", self.ca_bundle)):
            problems.append(problem)
        if self.audit_log and (problem := _not_there("AUDIT_LOG", str(Path(self.audit_log).parent), folder=True)):
            problems.append(problem)
        for old, new in RENAMED_SETTINGS.items():
            if _str(old):
                problems.append(f"{old} is now called {new}: change the name in the settings file")
        for name in REMOVED_SETTINGS:
            if _str(name):
                # never start without a protection the site asked for
                problems.append(f"{name} is no longer read: write the result policies in POLICY_FILE (see examples/policy.toml)")
        if self.policy_file:
            try:
                policies.load(self.policy_file)
            except PolicyError as exc:
                problems.append(str(exc))
        for name, url in (("SEMANTIC_SEARCH_URL", self.semantic_search_url), ("SEMANTIC_SEARCH_TOKEN_URL", self.semantic_search_token_url)):
            if url and not url.startswith("https://"):
                problems.append(f"{name} must be an https address: the caller's credential is sent to it")
        if self.semantic_search and not (("ldap" in modes and self.semantic_search_url) or ("knox" in modes and self.semantic_search_token_url)):
            problems.append("Semantic Search hands the caller's own sign-in to Knox: set SEMANTIC_SEARCH_URL with CALLER_AUTH=ldap, "
                            "or SEMANTIC_SEARCH_TOKEN_URL with CALLER_AUTH=knox (a token of CALLER_AUTH=oauth is not handed on)")
        if not (self.impala_hosts or self.ranger_url or self.atlas_url or self.semantic_search):
            problems.append("Configure at least one of IMPALA_HOSTS, RANGER_URL, ATLAS_URL, SEMANTIC_SEARCH_URL")
        return problems

    def warnings(self) -> list[str]:
        notes: list[str] = []
        if "none" in self.caller_auth:
            notes.append(f"CALLER_AUTH=none: every request runs as DEV_USER={self.dev_user}. Development only.")
        if "knox" in self.caller_auth and not self.knox_audience:
            notes.append("KNOX_AUDIENCE is empty: any token this Knox issued is accepted, whatever it was issued for. "
                         "Set it if the issuing topology puts an audience in its tokens.")
        if "ldap" in self.caller_auth and not self.tls_enabled and self.host not in {"127.0.0.1", "localhost", "::1"}:
            notes.append("LDAP caller auth without TLS sends passwords in clear text. Set MCP_TLS_CERT/MCP_TLS_KEY or front with a TLS proxy.")
        if "oauth" in self.caller_auth and self.semantic_search:
            notes.append("Semantic Search is not open to callers who sign in with OAUTH_ISSUER: their token was issued for "
                         "this server and is not handed to Knox.")
        if not self.impersonate:
            notes.append("IMPERSONATE=false: all calls run as the service identity, so Ranger policies are not applied per user.")
        return notes
