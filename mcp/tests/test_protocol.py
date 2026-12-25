"""The two ways an MCP client may ask, both answered by the same server: protocol revision 2026-07-28 (every request
by itself, no handshake, no session) and the revisions before it (a handshake first). Whichever way, a request runs
as the user whose credential it carries."""
import asyncio
import json
import time

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from test_server import HEADERS, app, call   # noqa: F401 - `app` is the fixture

NEWEST = "2026-07-28"
META = {"io.modelcontextprotocol/protocolVersion": NEWEST, "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"}}


def newest(client, method, params=None, auth=None, name=None):
    """A request as revision 2026-07-28 writes it: the revision and the method in headers, the revision again in _meta."""
    headers = {**HEADERS, "MCP-Protocol-Version": NEWEST, "Mcp-Method": method, **({"Mcp-Name": name} if name else {}),
               **({"Authorization": auth} if auth else {})}
    return client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": {**(params or {}), "_meta": META}})


def test_the_server_says_which_revisions_it_speaks_and_who_it_is(app, mint):
    answer = newest(app, "server/discover", auth="Bearer " + mint())
    assert answer.status_code == 200, answer.text
    found = answer.json()["result"]
    assert NEWEST in found["supportedVersions"]   # the revisions before it are reached with their handshake, below
    itself = found["_meta"]["io.modelcontextprotocol/serverInfo"]
    assert itself["name"] == "cloudera-mcp" and itself["version"]             # its own version, not the library's
    assert found["capabilities"]["tools"] == {"listChanged": False}           # the tools do not change while it runs


def test_a_request_of_the_newest_revision_needs_a_credential_like_any_other(app):
    answer = newest(app, "server/discover")
    assert answer.status_code == 401 and "Bearer" in answer.headers["www-authenticate"]


def test_a_tool_is_called_without_a_handshake_and_runs_as_the_caller(app, mint):
    answer = newest(app, "tools/call", {"name": "whoami", "arguments": {}}, auth="Bearer " + mint(sub="analyst"), name="whoami")
    assert answer.status_code == 200, answer.text
    result = answer.json()["result"]
    assert result["resultType"] == "complete" and not result["isError"]
    assert json.loads(result["content"][0]["text"])["user"] == "analyst"
    assert "mcp-session-id" not in answer.headers                             # nothing for a client to keep


def test_a_refusal_reads_the_same_whichever_way_it_was_asked(app, mint):
    auth = "Bearer " + mint()
    earlier, _ = call(app, "impala_execute_query", {"query": "delete from t"}, auth)
    later = newest(app, "tools/call", {"name": "impala_execute_query", "arguments": {"query": "delete from t"}}, auth,
                   name="impala_execute_query").json()["result"]
    assert earlier["isError"] and later["isError"]
    assert earlier["content"][0]["text"] == later["content"][0]["text"]
    assert earlier["content"][0]["text"].startswith("Error executing tool impala_execute_query: refused[query.read_only]: ")


@pytest.mark.parametrize("mode, spoken", [("auto", NEWEST), ("legacy", "2025-11-25")])
def test_a_real_client_is_served_either_way(knox_server, mint, mode, spoken):
    async def run():
        async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + mint(sub="analyst")}) as http:
            async with Client(streamable_http_client(knox_server.url, http_client=http), mode=mode) as client:
                tools = await client.list_tools()
                who = await client.call_tool("whoami", {})
                return client.protocol_version, client.server_info.name, [tool.name for tool in tools.tools], who

    version, name, tools, who = asyncio.run(run())
    assert (version, name) == (spoken, "cloudera-mcp")
    assert "impala_execute_query" in tools and json.loads(who.content[0].text)["user"] == "analyst"


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_people_asking_at_the_same_time_each_run_as_themselves(knox_server, mint, mode):
    people = [f"user{n}" for n in range(6)]
    plain = knox_server.impala.run

    def slow(user, sql, limit):
        time.sleep(0.02)   # long enough for the calls to overlap
        return plain(user, sql, limit)

    knox_server.impala.run = slow

    async def one(person):
        async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + mint(sub=person)}) as http:
            async with Client(streamable_http_client(knox_server.url, http_client=http), mode=mode) as client:
                for _ in range(4):
                    result = await client.call_tool("impala_execute_query", {"query": f"select '{person}' as asked_by"})
                    assert not result.is_error, result.content[0].text
                    assert json.loads((await client.call_tool("whoami", {})).content[0].text)["user"] == person

    async def everyone():
        await asyncio.gather(*(one(person) for person in people))

    asyncio.run(everyone())
    ran = knox_server.impala.calls
    assert len(ran) == len(people) * 4
    assert all(f"'{user}'" in sql for user, sql, _ in ran)                    # each statement ran as the person who sent it
