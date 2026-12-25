"""The tool reference (docs/en/tools.md, docs/ko/tools.md) is written from the code by docgen/tools.py.

These tests keep the three together: the pages, the code, and the Korean sentences. What a tool returns is held
against its `returns` in every other test as well (conftest.py: every_result_is_as_the_tool_says).
"""
import copy
import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from cloudera_mcp.tools.toolbox import Toolbox

ROOT = Path(__file__).resolve().parents[1]
RUN_IT = "run: python mcp/docgen/tools.py"


@pytest.fixture(scope="module")
def docgen():
    spec = importlib.util.spec_from_file_location("docgen_tools", ROOT / "docgen" / "tools.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_pages_are_what_the_code_says(docgen):
    for path, text in docgen.pages().items():
        assert path.exists(), f"{path.name} is not there; {RUN_IT}"
        assert path.read_text(encoding="utf-8") == text, f"docs/{path.parent.name}/{path.name} is not what the code says; {RUN_IT}"


def test_every_tool_says_what_it_returns_and_is_found_under_its_service(docgen):
    listed = docgen.tools()
    assert len(listed) > 20 and len({tool["name"] for tool in listed}) == len(listed)
    for tool in listed:
        returns = tool["returns"]
        assert returns, f"{tool['name']}: `returns` is empty"
        assert all(text.strip() and "\n" not in text for text in returns.values()), f"{tool['name']}: a field of `returns` says nothing"
        assert "*" not in returns or len(returns) == 1, f'{tool["name"]}: "*" stands for the whole record and goes alone'
        assert tool["title"] and tool["description"]
        assert tool["service"] == "server" or tool["name"].startswith(tool["service"] + "_")


def test_a_description_reaches_the_client_without_the_indentation_of_the_source(docgen):
    for tool in docgen.tools():
        lines = tool["description"].splitlines()
        assert lines[0] == lines[0].strip() and tool["description"] == tool["description"].strip()
        assert min((len(line) - len(line.lstrip()) for line in lines[1:] if line.strip()), default=0) == 0, tool["name"]


def test_the_korean_sentences_cover_the_code_and_nothing_else(docgen):
    listed, known, words = docgen.tools(), docgen.codes(), docgen.korean()
    assert docgen.missing(listed, known, words) == []

    lacking = copy.deepcopy(words)
    del lacking["tools"]["whoami"]["returns"]["user"]
    del lacking["codes"]["query.timeout"]
    del lacking["tools"]["impala_list_tables"]["arguments"]["database"]
    lacking["tools"]["impala_list_tables"]["arguments"]["schema"] = "..."
    lacking["tools"]["impala_drop_table"] = {"summary": "..."}
    lacking["tools"]["whoami"]["returns"]["shoe_size"] = "..."
    assert docgen.missing(listed, known, lacking) == [
        "tools.whoami.returns.user is missing", "tools.whoami.returns.shoe_size: the tool has no such field",
        "tools.impala_list_tables.arguments.database is missing", "tools.impala_list_tables.arguments.schema: the tool has no such argument",
        "tools.impala_drop_table: the server has no such tool", 'codes."query.timeout" is missing']


def test_what_an_argument_is_goes_to_the_page_and_not_to_the_client(docgen):
    """`arguments` in a tool's decorator is for people, as `returns` is. A client is sent an argument's name, type and
    default and nothing else: a line added for the page does not make the tool list a model reads any longer."""
    listed = docgen.tools()
    assert sum(len(tool["arguments"]) for tool in listed) > 50
    for tool in listed:
        for argument in tool["arguments"]:
            assert argument["about"].strip() and "\n" not in argument["about"], f"{tool['name']}.{argument['name']} says nothing"
            assert "description" not in argument["schema"], f"{tool['name']}.{argument['name']}: what the page says would go to clients too"
    query = next(tool for tool in listed if tool["name"] == "impala_execute_query")
    assert [(argument["name"], argument["required"], argument["schema"].get("default")) for argument in query["arguments"]] == [
        ("query", True, None), ("limit", False, 0)]


def test_every_tool_has_an_example_that_its_own_code_returned(docgen):
    """An example is one call of the tool against the made-up cluster of docgen/example_cluster.py: what the page shows
    is what the code returned, so it shows what the code does to an answer."""
    listed, shown = docgen.tools(), docgen.examples()
    assert docgen.unfit(listed, shown) == [] and set(shown) == {tool["name"] for tool in listed}
    for tool in listed:
        example = shown[tool["name"]]
        assert set(example["arguments"]) <= {argument["name"] for argument in tool["arguments"]}, tool["name"]
        assert example["result"], f"{tool['name']}: the example came back empty"
    assert shown["semantic_search_query_documents"]["result"]["hits"][0]["source"]["embedding"] == "<vector of 768 numbers left out>"
    assert shown["semantic_search_list_indices"]["result"]["hidden"] == 1
    assert shown["ranger_search_policies"]["result"]["policies"][0]["type"] == "row_filter"
    assert shown["impala_get_table_details"]["result"]["partition_columns"] == [{"name": "order_dt", "type": "date", "comment": "order date"}]


def test_an_example_that_does_not_fit_the_tools_is_noticed(docgen):
    listed, shown = docgen.tools(), docgen.examples()
    wrong = dict(shown, impala_drop_table=None, whoami={"arguments": {}, "result": {"user": "analyst", "shoe_size": 42}})
    del wrong["impala_list_tables"]
    assert docgen.unfit(listed, wrong) == [
        "impala_list_tables has no example", "impala_drop_table: the server has no such tool",
        "whoami: the example returns `shoe_size`, which the tool does not say it returns"]


def test_an_example_is_laid_out_for_reading(docgen):
    assert docgen.pretty({"a": 1, "b": [1, 2], "c": {}}) == '{"a": 1, "b": [1, 2], "c": {}}'
    long = {"rows": [["x" * 60, 1], ["y" * 60, 2]]}
    assert docgen.pretty(long) == '{\n  "rows": [\n    ["' + "x" * 60 + '", 1],\n    ["' + "y" * 60 + '", 2]\n  ]\n}'
    assert docgen.example({"arguments": {}, "result": {"plan": "a\nb", "n": 1}}, docgen.ENGLISH["labels"], False) == [
        "**Example**", "", "Arguments:", "", "```json", "{}", "```", "",
        "Result:", "", "```json", '{"plan": "(text, shown below)", "n": 1}', "```", "",
        "`plan`, the text:", "", "```text", "a", "b", "```", ""]
    assert docgen.example({"arguments": {"id": 1}, "result": {"id": 1}}, docgen.ENGLISH["labels"], True)[-2:] == [
        "The record is a shortened sample of what the service gives. A real one has more fields.", ""]


def test_a_tool_describes_every_argument_it_takes_and_no_other():
    box = Toolbox(SimpleNamespace(tool=lambda **said: (lambda fn: fn)), SimpleNamespace(disabled_tools=[], rate_limit_per_minute=0), None)
    with pytest.raises(ValueError, match=r"demo_search: `arguments` describes \['query'\], the function takes \['limit', 'query'\]"):
        @box.tool("Demo", arguments={"query": "what to look for"}, returns={"hits": "what was found"})
        async def demo_search(query: str, limit: int = 10) -> dict:
            return {}
    with pytest.raises(ValueError, match="demo_get"):
        @box.tool("Demo", returns={"name": "its name"})
        async def demo_get(guid: str) -> dict:
            return {}
    with pytest.raises(ValueError, match="demo_list"):
        @box.tool("Demo", arguments={"limit": "how many"}, returns={"names": "the names"})
        async def demo_list() -> dict:
            return {}


def test_a_refusal_is_told_from_a_notice(docgen):
    known = docgen.codes()
    refusals = {code for code, about in known.items() if about["refusal"]}
    # a notice that became a refusal, or the other way round, changes what a client has to handle: it is decided here
    assert refusals == {"query.single_statement", "query.read_only", "query.unreadable", "query.timeout", "server.rate_limited",
                        "small_count.unverifiable"}
    assert set(known) == set(docgen.ENGLISH["codes"]) and all(about["sentence"] for about in known.values())


def test_a_description_becomes_markdown_and_keeps_its_examples(docgen):
    described = ('Search with a * pattern, as `SELECT *` does.\n'
                 'It goes on here.\n'
                 '\n'
                 'The query is one of:\n'
                 '  {"match": {...}}      keyword search\n'
                 '  {"neural": {...}}     semantic search\n'
                 'Then a last word about <limit>.')
    assert docgen.prose(described) == [
        "Search with a \\* pattern, as `SELECT *` does. It goes on here.", "",
        "The query is one of:", "",
        "```text", '{"match": {...}}      keyword search', '{"neural": {...}}     semantic search', "```", "",
        "Then a last word about &lt;limit>.", ""]
    assert docgen.cell("a | b\n  c") == "a \\| b c"


def test_an_argument_type_reads_as_a_person_would_say_it(docgen):
    types = docgen.ENGLISH["types"]
    assert docgen.type_of({"type": "string"}, types) == "string"
    assert docgen.type_of({"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "null"}], "default": None}, types) == "list of strings"
    assert docgen.type_of({"anyOf": [{"type": "object", "additionalProperties": True}, {"type": "null"}]}, types) == "object"
    assert docgen.type_of({}, types) == "any"


def test_the_check_reports_a_page_that_fell_behind_and_writes_nothing(docgen, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(docgen, "PAGES", tmp_path / "docs")
    assert docgen.main(["--check"]) == 1 and not (tmp_path / "docs").exists()
    assert "Run: python mcp/docgen/tools.py" in capsys.readouterr().out
    assert docgen.main([]) == 0
    english, korean = tmp_path / "docs" / "en" / "tools.md", tmp_path / "docs" / "ko" / "tools.md"
    headed = [len(re.findall(r"^### [a-z_]+$", page.read_text(encoding="utf-8"), re.M)) for page in (english, korean)]   # a tool's heading is its name
    assert headed == [len(docgen.tools())] * 2
    assert docgen.main(["--check"]) == 0
    korean.write_text(korean.read_text(encoding="utf-8").replace("도구 명세", "도구 목록"), encoding="utf-8")
    assert docgen.main(["--check"]) == 1 and "docs/ko/tools.md" in capsys.readouterr().out
