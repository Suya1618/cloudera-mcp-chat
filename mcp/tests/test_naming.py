"""The naming rules of mcp/README.md, "Naming rules and promises", kept by tests: a name that breaks one fails here, before it ships.

Settings, tool names and arguments, and notice codes are promises to the sites that use this server. A new one is
free to choose; a shipped one is not free to change.
"""
import dataclasses
import os
import re
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from cloudera_mcp import server as server_module
from cloudera_mcp.messages import DEFAULTS
from cloudera_mcp.policies import BUILT_IN
from cloudera_mcp.settings import RENAMED_SETTINGS, Settings, load_env_file

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "deploy" / "cloudera-mcp.env.example"
SOURCE = ROOT / "src" / "cloudera_mcp"
SERVICES = ("impala", "ranger", "atlas", "semantic_search")
VERBS = ("list", "get", "search", "describe", "execute", "explain", "query", "count")
# The one word for a thing every tool has: a tool that calls it something else is corrected here.
OTHER_WORDS = {"limit": {"size", "max_results", "page_size", "top", "max"}, "offset": {"start", "skip", "page", "from_"},
               "database": {"db", "schema", "database_name"}, "table": {"table_name", "tbl"},
               "user": {"username", "user_name", "request_user", "account"}}
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


# ── settings ────────────────────────────────────────────────────────────────────────────────
def names_the_code_reads() -> tuple[set[str], set[str]]:
    text = (SOURCE / "settings.py").read_text()
    read = set(re.findall(r'\b_(?:str|int|flag|list|pairs|base_url|secret)\("([A-Z][A-Z0-9_]*)"', text))
    read |= set(re.findall(r'os\.getenv\("([A-Z][A-Z0-9_]*)"', text))
    return read, set(re.findall(r'\b_secret\("([A-Z][A-Z0-9_]*)"', text))


def names_in_the_example() -> set[str]:
    return set(re.findall(r"^#? ?([A-Z][A-Z0-9_]*)=", EXAMPLE.read_text(), re.M))


def test_the_example_file_lists_every_setting_the_server_reads_and_no_other():
    read, secrets = names_the_code_reads()
    listed = names_in_the_example()
    assert len(read) > 50   # the pattern above still finds them
    missing = {name for name in read if name not in listed and not (name in secrets and f"{name}_FILE" in listed)}
    unknown = {name for name in listed if name not in read and not (name.endswith("_FILE") and name[:-5] in secrets)}
    assert not missing, f"read by settings.py but not in {EXAMPLE.name}: {sorted(missing)}"
    assert not unknown, f"in {EXAMPLE.name} but not read by settings.py: {sorted(unknown)}"


def test_the_example_file_can_be_used_as_it_is_written(monkeypatch):
    before = dict(os.environ)
    for name in names_in_the_example():
        monkeypatch.delenv(name, raising=False)
    try:
        load_env_file(str(EXAMPLE))
        written = {name: value for name, value in os.environ.items() if before.get(name) != value}
        assert written["MCP_HOST"] == "127.0.0.1" and written["IMPALA_PORT"] == "28000"
        assert not [name for name, value in written.items() if "#" in value]      # a comment is never part of a value
        settings = Settings()
        assert settings.impersonate is True and settings.caller_auth == ["knox", "ldap"] and settings.impala_port == 28000
    finally:
        for name in set(os.environ) - set(before):
            del os.environ[name]


def test_a_setting_that_is_a_length_of_time_says_its_unit():
    for field in dataclasses.fields(Settings):
        if re.search(r"timeout|window|(?<![a-z])cache|leeway|renew", field.name):   # krb_ccache is a file, not a time
            assert field.name.endswith("_seconds"), f"{field.name}: a time setting ends in _SECONDS"
    read, _ = names_the_code_reads()
    assert not [name for name in read if re.search(r"TIMEOUT|WINDOW|(?<![A-Z])CACHE|LEEWAY|RENEW", name) and not name.endswith("_SECONDS")]


def test_no_setting_is_read_under_a_name_that_was_given_up():
    read, _ = names_the_code_reads()
    assert not read & set(RENAMED_SETTINGS) and set(RENAMED_SETTINGS.values()) - {"BACKEND_PASSWORD_FILE"} <= read


# ── tools ───────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def tools(monkeypatch):
    """Every tool the server can offer: all four services switched on."""
    for name, value in {"CALLER_AUTH": "none", "DEV_USER": "tester", "BACKEND_AUTH": "basic", "BACKEND_USER": "svc",
                        "BACKEND_PASSWORD": "pw", "IMPALA_HOSTS": "impala.example", "RANGER_URL": "https://ranger.example:6182",
                        "ATLAS_URL": "https://atlas.example:31443",
                        "SEMANTIC_SEARCH_URL": "https://knox.example:8443/gateway/cdp-proxy-api/opensearch"}.items():
        monkeypatch.setenv(name, value)
    with TestClient(server_module.build(Settings()).app) as client:
        answer = client.post("/mcp", headers=HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    return answer.json()["result"]["tools"]


def test_a_tool_is_named_service_verb_object(tools):
    named = re.compile(rf"^({'|'.join(SERVICES)})_({'|'.join(VERBS)})_[a-z]+(_[a-z]+)*$")
    assert len(tools) > 20
    wrong = [tool["name"] for tool in tools if tool["name"] != "whoami" and not named.match(tool["name"])]
    assert not wrong, f"not service_verb_object: {wrong}"
    assert {tool["name"].split("_")[0] for tool in tools} == {"whoami", "impala", "ranger", "atlas", "semantic"}


def test_tools_call_the_same_thing_by_the_same_word(tools):
    wrong = [(tool["name"], argument, word) for tool in tools for argument in tool["inputSchema"].get("properties", {})
             for word, others in OTHER_WORDS.items() if argument in others]
    assert not wrong, f"(tool, argument, the word to use): {wrong}"
    for tool in tools:   # a tool that pages takes both, so that a caller can go on from where a list stopped
        arguments = set(tool["inputSchema"].get("properties", {}))
        assert "offset" not in arguments or "limit" in arguments, tool["name"]


def test_every_tool_only_reads_and_says_so(tools):
    assert not [tool["name"] for tool in tools if not (tool.get("annotations") or {}).get("readOnlyHint")]


def test_a_service_has_one_name_in_files_as_in_tools():
    tool_files = {path.stem for path in (SOURCE / "tools").glob("*.py")} - {"__init__", "toolbox"}
    client_files = {path.stem for path in (SOURCE / "clients").glob("*.py")} - {"__init__"}
    assert tool_files == set(SERVICES)
    assert client_files == {"impala", "rest", "semantic_search"}   # Ranger and Atlas share one REST client


# ── notice and refusal codes ────────────────────────────────────────────────────────────────
def test_a_code_is_area_dot_what_and_the_area_is_the_server_or_a_policy():
    areas = {"query", "server"} | set(BUILT_IN)
    for code in DEFAULTS:
        assert re.fullmatch(r"[a-z_]+\.[a-z_]+", code), code
        assert code.split(".")[0] in areas, f"{code}: the part before the dot is query, server, or the name of a policy"
