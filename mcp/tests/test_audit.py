"""The record of tool calls and rejected sign-ins, what a client is told about each tool, and switching tools off."""
import json
import logging

import pytest
from starlette.testclient import TestClient

from cloudera_mcp import server as server_module
from cloudera_mcp.audit import outcome_of
from cloudera_mcp.settings import Settings
from cloudera_mcp.errors import QueryRejected, UpstreamError

from conftest import basic
from test_server import FakeHttp, FakeImpala, app, call, rpc  # noqa: F401  (app is a fixture)


def lines(caplog) -> list[dict]:
    return [json.loads(record.getMessage()) for record in caplog.records if record.name == "cloudera_mcp.audit"]


def test_every_tool_says_it_only_reads_and_has_a_title(app, mint):
    tools = rpc(app, "tools/list", auth=f"Bearer {mint()}").json()["result"]["tools"]
    assert len(tools) == len(app.tools) > 10
    for tool in tools:
        hints = tool["annotations"]
        assert hints["readOnlyHint"] is True and hints["destructiveHint"] is False and hints["openWorldHint"] is False, tool["name"]
        assert tool.get("title") and tool["description"], tool["name"]
    described = {tool["name"]: tool for tool in tools}["impala_execute_query"]
    assert described["inputSchema"]["required"] == ["query"] and described["inputSchema"]["properties"]["limit"]["type"] == "integer"


def test_a_call_is_recorded_with_who_what_and_how_it_ended_but_not_what_came_back(app, mint, caplog):
    caplog.set_level(logging.INFO, logger="cloudera_mcp.audit")
    token = f"Bearer {mint()}"
    response = app.post("/mcp", headers={"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
                                         "Authorization": token, "X-Query-Session": "session-0001"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "impala_execute_query", "arguments": {"query": "select name from t", "limit": 5}}})
    assert response.status_code == 200
    (line,) = lines(caplog)
    assert line["event"] == "tool_call" and line["user"] == "advisor" and line["tool"] == "impala_execute_query"
    assert line["outcome"] == "ok" and line["rows"] == 2 and line["session"] == "session-0001" and line["client"] == "testclient"
    assert line["arguments"] == {"query": "select name from t", "limit": 5} and len(line["statement_sha256"]) == 16
    assert line["time"].endswith("Z") and isinstance(line["duration_ms"], int)
    assert "orders" not in json.dumps(line) and "code" not in line and "error" not in line     # no row of the result

    call(app, "impala_execute_query", {"query": "drop table t"}, token)
    call(app, "impala_list_tables", {"database": "a; drop"}, token)
    refused, invalid = lines(caplog)[1:]
    assert (refused["outcome"], refused["code"]) == ("refused", "query.read_only") and refused["error"].startswith("refused[query.read_only]")
    assert invalid["outcome"] == "invalid" and "code" not in invalid


def test_a_rejected_sign_in_is_recorded_without_the_password(app, caplog):
    caplog.set_level(logging.INFO, logger="cloudera_mcp.audit")
    assert rpc(app, "tools/list", auth=basic("advisor", "wrong-secret-1")).status_code == 401
    assert rpc(app, "tools/list").status_code == 401
    first, second = lines(caplog)
    assert first["event"] == "auth_rejected" and first["client"] == "testclient" and "reason" in first and "user" not in first
    assert second["reason"] == "missing or unsupported credentials"
    assert "wrong-secret-1" not in caplog.text and basic("advisor", "wrong-secret-1") not in caplog.text


def serve(monkeypatch, **env):
    for key, value in dict({"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa:636", "LDAP_USER_DN_PATTERN": "uid={user},cn=users,dc=x",
                            "BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw", "IMPALA_HOSTS": "impala.example",
                            "RANGER_URL": "https://ranger.example:6182"}, **env).items():
        monkeypatch.setenv(key, value)
    impala, http = FakeImpala(), FakeHttp()
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: impala)
    monkeypatch.setattr(server_module, "ClusterHttp", lambda settings, kerberos: http)
    settings = Settings()
    assert settings.check() == []
    built = server_module.build(settings)
    built.authenticator.ldap._bind = lambda user, password: None
    return TestClient(built.app), built


def test_the_record_goes_to_the_file_when_one_is_named_and_can_leave_out_what_was_passed_in(monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    path = tmp_path / "audit.jsonl"
    client, _ = serve(monkeypatch, AUDIT_LOG=str(path), AUDIT_LOG_ARGUMENTS="false")
    with client:
        call(client, "impala_execute_query", {"query": "select secret_word from t"}, basic("advisor", "pw-1"))
        (line,) = [json.loads(text) for text in path.read_text().splitlines()]
        assert line["tool"] == "impala_execute_query" and line["user"] == "advisor" and "arguments" not in line
        assert len(line["statement_sha256"]) == 16 and "secret_word" not in path.read_text()
        assert lines(caplog) == []                                    # not repeated in the server's own log
        path.rename(tmp_path / "audit.jsonl.1")                       # what logrotate does
        call(client, "whoami", {}, basic("advisor", "pw-1"))
        assert json.loads(path.read_text())["tool"] == "whoami"       # the file was opened again under its name
    assert Settings().check() == [] and "AUDIT_LOG" in " ".join(dict_check(monkeypatch, tmp_path))


def dict_check(monkeypatch, tmp_path) -> list[str]:
    monkeypatch.setenv("AUDIT_LOG", str(tmp_path / "no-such-folder" / "audit.jsonl"))
    return Settings().check()


def test_a_tool_can_be_switched_off_and_a_name_that_is_not_a_tool_stops_the_server(monkeypatch):
    client, built = serve(monkeypatch, DISABLED_TOOLS="ranger_search_access_audits, impala_execute_query")
    assert "ranger_search_access_audits" not in built.tools and "impala_execute_query" not in built.tools
    assert "ranger_search_policies" in built.tools and "impala_list_tables" in built.tools
    with client:
        listed = [tool["name"] for tool in rpc(client, "tools/list", auth=basic("advisor", "pw-1")).json()["result"]["tools"]]
        assert listed == built.tools
        result, _ = call(client, "impala_execute_query", {"query": "select 1"}, basic("advisor", "pw-1"))
        assert result["isError"] and "Unknown tool" in result["content"][0]["text"]
    monkeypatch.setenv("DISABLED_TOOLS", "impala_run_anything")
    with pytest.raises(ValueError, match="DISABLED_TOOLS names tools this server does not have: impala_run_anything"):
        server_module.build(Settings())
    assert server_module.main(["--check"]) == 2


def test_how_a_call_ended_is_told_apart():
    assert outcome_of(None) == ("ok", "")
    assert outcome_of(QueryRejected("문장", "small_count.detail")) == ("refused", "small_count.detail")
    assert outcome_of(QueryRejected("invalid table name: 'a b'")) == ("invalid", "")
    assert outcome_of(UpstreamError(403, "forbidden")) == ("denied", "")
    assert outcome_of(RuntimeError("AuthorizationException: User 'a' does not have privileges to execute 'SELECT' on: db.t")) == ("denied", "")
    assert outcome_of(UpstreamError(500, "boom")) == ("error", "") and outcome_of(ValueError("bad")) == ("invalid", "")
