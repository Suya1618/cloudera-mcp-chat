"""End to end through the real ASGI app: authentication, then a tool call that must see the caller."""
import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from cloudera_mcp import server as server_module
from cloudera_mcp.settings import Settings

from conftest import basic, to_toml

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def rpc(client, method, params=None, auth=None, ident=1):
    headers = dict(HEADERS, **({"Authorization": auth} if auth else {}))
    return client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}})


def call(client, name, arguments=None, auth=None):
    response = rpc(client, "tools/call", {"name": name, "arguments": arguments or {}}, auth)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    return result, (json.loads(result["content"][0]["text"]) if not result.get("isError") else None)


class FakeImpala:
    def __init__(self):
        self.calls = []

    def run(self, user, sql, limit):
        self.calls.append((user, sql, limit))
        return {"columns": ["name"], "rows": [["orders"], ["offices"]], "row_count": 2, "truncated": False, "duration_ms": 1}


class FakeHttp:
    def __init__(self):
        self.calls = []

    def request(self, method, base_url, path, user, params=None, body=None):
        self.calls.append((method, base_url, path, user, params, body))
        if path.endswith("service-headers"):
            return [{"id": 5, "name": "cm_hive", "type": "hive", "isEnabled": True}]
        return {"entities": [{"guid": "g-12345678", "typeName": "hive_table", "attributes": {"name": "orders"}}]}


@pytest.fixture
def app(monkeypatch, jwks_file):
    monkeypatch.setenv("CALLER_AUTH", "knox,ldap")
    monkeypatch.setenv("KNOX_JWKS_FILE", jwks_file)
    monkeypatch.setenv("LDAP_URL", "ldaps://ipa:636")
    monkeypatch.setenv("LDAP_USER_DN_PATTERN", "uid={user},cn=users,dc=x")
    monkeypatch.setenv("BACKEND_AUTH", "basic")
    monkeypatch.setenv("BACKEND_USER", "svc")
    monkeypatch.setenv("BACKEND_PASSWORD", "pw")
    monkeypatch.setenv("IMPALA_HOSTS", "impala.example")
    monkeypatch.setenv("RANGER_URL", "https://ranger.example:6182")
    monkeypatch.setenv("ATLAS_URL", "https://atlas.example:31443")
    impala, http = FakeImpala(), FakeHttp()
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: impala)
    monkeypatch.setattr(server_module, "ClusterHttp", lambda settings, kerberos: http)
    settings = Settings()
    assert settings.check() == []
    asgi, tools, _, authenticator, *_ = server_module.build(settings)
    authenticator.ldap._bind = lambda user, password: None if password == "right" else (_ for _ in ()).throw(
        __import__("cloudera_mcp.errors", fromlist=["AuthError"]).AuthError("bad"))
    with TestClient(asgi) as client:
        client.impala, client.http, client.tools, client.settings = impala, http, tools, settings
        yield client


def test_health_needs_no_credentials(app):
    body = app.get("/healthz").json()
    assert body["status"] == "ok" and body["tools"] == len(app.tools)


def test_missing_and_bad_credentials_get_401_before_any_tool(app, mint):
    for auth in (None, "Bearer not-a-token", basic("advisor", "wrong"), "Bearer " + mint(exp=1)):
        response = rpc(app, "tools/call", {"name": "impala_list_tables", "arguments": {}}, auth)
        assert response.status_code == 401
        challenges = response.headers.get_list("www-authenticate")
        assert any(c.startswith("Bearer") for c in challenges) and any(c.startswith("Basic") for c in challenges)
    assert app.impala.calls == []


def test_tools_are_listed(app, mint):
    names = {t["name"] for t in rpc(app, "tools/list", auth="Bearer " + mint()).json()["result"]["tools"]}
    assert {"whoami", "impala_execute_query", "ranger_search_policies", "atlas_search_entities"} <= names
    assert names == set(app.tools)


def test_knox_and_ldap_callers_run_as_themselves(app, mint):
    _, who = call(app, "whoami", auth="Bearer " + mint(sub="advisor"))
    assert who["user"] == "advisor"
    _, who = call(app, "whoami", auth=basic("admin_user", "right"))
    assert who["user"] == "admin_user"

    call(app, "impala_list_tables", {"database": "sales"}, auth="Bearer " + mint(sub="advisor"))
    call(app, "impala_execute_query", {"query": "select 1", "limit": 7}, auth=basic("admin_user", "right"))
    assert app.impala.calls == [("advisor", "SHOW TABLES IN `sales`", app.settings.query_max_limit),
                                ("admin_user", "select 1", 7)]

    call(app, "ranger_list_services", auth="Bearer " + mint(sub="planner"))
    call(app, "atlas_search_entities", {"type_name": "hive_table"}, auth="Bearer " + mint(sub="analyst"))
    assert [(c[2], c[3]) for c in app.http.calls] == [("service/public/v2/api/service-headers", "planner"),
                                                      ("api/atlas/v2/search/basic", "analyst")]


def test_write_statement_and_bad_identifier_are_refused(app, mint):
    auth = "Bearer " + mint()
    result, _ = call(app, "impala_execute_query", {"query": "drop table sales.orders"}, auth)
    assert result["isError"] and "refused[query.read_only]: " in result["content"][0]["text"]
    result, _ = call(app, "impala_describe_table", {"table": "t`; drop table x"}, auth)
    assert result["isError"]
    assert app.impala.calls == []


def test_query_limit_is_capped(app, mint):
    call(app, "impala_execute_query", {"query": "select 1", "limit": 10**9}, "Bearer " + mint())
    assert app.impala.calls[-1][2] == app.settings.query_max_limit


def test_allowed_users_restricts_access(app, mint):
    app.settings.allowed_users.append("admin_user")
    assert rpc(app, "tools/list", auth="Bearer " + mint(sub="advisor")).status_code == 403
    assert rpc(app, "tools/list", auth="Bearer " + mint(sub="admin_user")).status_code == 200


class RoleImpala:
    """Returns what the database would return for each role: surrogates and masks for customers the account may not see."""
    def __init__(self):
        self.calls = []

    def run(self, user, sql, limit):
        self.calls.append((user, sql))
        if "count(" in sql.lower() and "sc_guard_k" in sql.lower():   # aggregate for an aggregate-only account
            return {"columns": ["지점", "대표", "고객수", "sc_guard_k"], "rows": [["B101", "MXKQTZPW", 40, 40], ["B102", "MQWERTYU", 3, 3]], "row_count": 2, "truncated": False}
        if "sc_guard_ck" in sql.lower():                              # customer-level rows with the helper column
            return {"columns": ["등급", "계약번호", "sc_guard_ck"], "rows": [["VIP", "4100381207", "M9930148"], ["일반", "41RTYHGB52", "MBVCXZLK"]], "row_count": 2, "truncated": False}
        return {"columns": ["계약번호", "고객번호"], "rows": [["41ZKQWMP07", "M9930148"], ["4100381207", "M4071253"]], "row_count": 2, "truncated": False}


@pytest.fixture
def role_app(monkeypatch, jwks_file, tmp_path):
    own = Path(__file__).resolve().parents[1] / "examples" / "policies" / "own_customers.py"   # a site's own policy
    policy_file = tmp_path / "policy.toml"
    policy_file.write_text(to_toml({
        "common": {"schema": {"key": "customer_no", "direct": ["customers", "contracts"], "paths": {}, "safe": ["offices"]},
                   "masked_values": [r"^\d{2}[A-Z]{6}\d{2}$", r"^M[A-Z]{7}$", r"^\*{3}$"]},
        "policies": [{"use": "small_count", "users": ["hq_mgr"]},
                     {"use": f"{own}:OwnCustomers", "users": ["advisor"]},
                     {"use": "display_masks", "masks": [[r"^(\d{2})[A-Z]{6}(\d{2})$", r"\1******\2"], [r"^M[A-Z]{7}$", "M*******"]]}]}))
    for key, value in {"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa:636", "LDAP_USER_DN_PATTERN": "uid={user},cn=users,dc=x", "BACKEND_AUTH": "basic",
                       "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw", "IMPALA_HOSTS": "impala.example",
                       "POLICY_FILE": str(policy_file)}.items():
        monkeypatch.setenv(key, value)
    impala = RoleImpala()
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: impala)
    monkeypatch.setattr(server_module, "ClusterHttp", lambda settings, kerberos: None)
    settings = Settings()
    assert settings.check() == []
    asgi, tools, _, authenticator, *_ = server_module.build(settings)
    authenticator.ldap._bind = lambda user, password: None
    with TestClient(asgi) as client:
        client.impala = impala
        yield client


def test_results_are_released_according_to_the_role(role_app):
    from conftest import basic, to_toml
    ask = lambda user, sql: call(role_app, "impala_execute_query", {"query": sql}, basic(user, "x"))[1]
    assert role_app.get("/healthz").json()["policies"] == 3

    # a branch manager sees the account surrogate in the documented masked form; the statement runs as written
    out = ask("branch_mgr", "SELECT contract_no, customer_no FROM sales.contracts")
    assert out["rows"] == [["41******07", "M9930148"], ["4100381207", "M4071253"]]
    assert role_app.impala.calls[-1] == ("branch_mgr", "SELECT contract_no, customer_no FROM sales.contracts")

    # a PB gets customer-level rows of own customers only, without the helper column
    out = ask("advisor", "SELECT grade, contract_no FROM sales.contracts")
    assert out["columns"] == ["등급", "계약번호"] and out["rows"] == [["VIP", "4100381207"]] and "본인이 관리하는 고객" in out["notice"]
    assert "sc_guard_ck" in role_app.impala.calls[-1][1].lower()
    # ... and an aggregate over the branch runs as written
    ask("advisor", "SELECT COUNT(*) FROM sales.customers")
    assert role_app.impala.calls[-1][1] == "SELECT COUNT(*) FROM sales.customers"

    # an aggregate-only account: the small group is suppressed and the column with customer identification is left out
    out = ask("hq_mgr", "SELECT home_office_cd, MAX(customer_no), COUNT(*) FROM sales.customers GROUP BY home_office_cd")
    assert out["columns"] == ["지점", "고객수"] and out["rows"] == [["B101", 40]]
    assert "5명 미만" in out["notice"] and "고객 식별 정보" in out["notice"] and "MXKQTZPW" not in json.dumps(out, ensure_ascii=False)
