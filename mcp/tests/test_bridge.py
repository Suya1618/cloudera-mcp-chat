"""The stdio bridge: a client that can only start a local program reaches the remote server through it, as the person
whose credential the bridge was given. The remote server here is this server on a socket of this machine."""
import asyncio
import base64

import pytest
from mcp import Client, MCPError

from cloudera_mcp.bridge import Credential, build_server


def through_bridge(url, env, work):
    """Run `work(client)` with an MCP client connected to a bridge that forwards to `url`."""
    async def run():
        async with Client(build_server(url, Credential(env=env), True)) as client:
            return await work(client)

    return asyncio.run(run())


def test_the_remote_tools_are_listed_and_called_as_the_person_the_token_names(knox_server, mint):
    async def work(client):
        tools = await client.list_tools()
        who = await client.call_tool("whoami", {})
        rows = await client.call_tool("impala_list_tables", {"database": "sales"})
        return [tool.name for tool in tools.tools], who, rows

    tools, who, rows = through_bridge(knox_server.url, {"CLOUDERA_MCP_TOKEN": mint(sub="analyst")}, work)
    assert "impala_execute_query" in tools and '"user":"analyst"' in who.content[0].text and not rows.is_error
    assert knox_server.impala.calls[-1][0] == "analyst"
    assert knox_server.got == ["2026-07-28"] * 3                              # one request a call, no handshake before it


def test_a_refusal_of_the_remote_server_is_passed_on_as_it_is(knox_server, mint):
    async def work(client):
        return await client.call_tool("impala_execute_query", {"query": "drop table t"})

    result = through_bridge(knox_server.url, {"CLOUDERA_MCP_TOKEN": mint()}, work)
    assert result.is_error and "refused[query.read_only]: " in result.content[0].text


def test_a_credential_the_remote_server_refuses_is_tried_once_and_named(knox_server):
    async def work(client):
        with pytest.raises(MCPError) as listed:
            await client.list_tools()
        return listed.value.error.message, await client.call_tool("whoami", {})

    message, result = through_bridge(knox_server.url, {"CLOUDERA_MCP_TOKEN": "not-a-token"}, work)
    said = "cloudera-mcp bridge: remote server answered HTTP 401 (credential missing, wrong or expired)"
    assert message == said and result.is_error and result.content[0].text == said
    assert len(knox_server.got) == 2   # once a call: a wrong password tried twice would count twice against the account


def test_an_older_remote_server_is_asked_the_earlier_way_from_then_on(knox_server, mint):
    knox_server.earlier_only = True

    async def work(client):
        first = await client.call_tool("whoami", {})
        second = await client.call_tool("whoami", {})
        return first, second

    first, second = through_bridge(knox_server.url, {"CLOUDERA_MCP_TOKEN": mint(sub="analyst")}, work)
    assert not first.is_error and not second.is_error and '"user":"analyst"' in second.content[0].text
    assert knox_server.got.count("2026-07-28") == 1                           # asked the newest way once, and never again
    assert knox_server.got[1] == ""                                           # then the handshake of the earlier revisions


def test_a_remote_server_that_is_not_there_is_reported_and_the_bridge_goes_on(mint):
    async def work(client):
        return await client.call_tool("whoami", {})

    result = through_bridge("http://127.0.0.1:9/mcp", {"CLOUDERA_MCP_TOKEN": mint()}, work)
    assert result.is_error and result.content[0].text.startswith("cloudera-mcp bridge: ")


def test_the_credential_is_a_token_or_a_name_and_password_and_one_of_them_is_needed():
    assert Credential(env={"CLOUDERA_MCP_TOKEN": " abc "}).header() == "Bearer abc"
    basic = Credential(env={"CLOUDERA_MCP_USER": "advisor", "CLOUDERA_MCP_PASSWORD": "p:w"}).header()
    assert base64.b64decode(basic.removeprefix("Basic ")).decode() == "advisor:p:w"
    with pytest.raises(SystemExit):
        Credential(env={})
