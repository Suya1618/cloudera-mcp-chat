#!/usr/bin/env python3
"""Writes the tool reference, docs/en/tools.md and docs/ko/tools.md, from the code.

    python mcp/docgen/tools.py            write both pages
    python mcp/docgen/tools.py --check    write nothing; exit 1 when a page is not what the code says

What a page says about a tool is the tool's own: its name and title, its description (the docstring, which is what
an AI client reads), its arguments (the function's signature, and `arguments` in the tool's decorator: what each one
is) and its result (`returns` in the decorator). `arguments` and `returns` are for the pages only: no client is sent them.
Each tool also has an example: one call and what came back, from running the tool's own code against the made-up
cluster in example_cluster.py beside this file. An example cannot say what the code does not do.
The English page needs nothing else. The Korean page takes its sentences from tools.ko.toml beside this file.

A tool, a result field or a code without its Korean sentence stops the script, and tests/test_tool_reference.py runs
the script's check: a page cannot fall behind the code unnoticed, in either language.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import re
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
PAGES = HERE.parents[1] / "docs"
KOREAN = HERE / "tools.ko.toml"
SCRIPT = "mcp/docgen/tools.py"

# service: (the prefix of its tools' names, the setting that switches it on)
SERVICES = {"server": ("", ""), "impala": ("impala_", "IMPALA_HOSTS"), "ranger": ("ranger_", "RANGER_URL"),
            "atlas": ("atlas_", "ATLAS_URL"),
            "semantic_search": ("semantic_search_", "SEMANTIC_SEARCH_URL` / `SEMANTIC_SEARCH_TOKEN_URL")}

ENGLISH = {
    "page": {
        "title": "Tool reference",
        "other_language": "[한국어](../ko/tools.md)",
        "this_language": "English",
        "count": "The server offers {tools} tools. All of them read; none writes.",
        "intro": [
            "Every tool runs as the signed-in user. What comes back is what the cluster lets that user see: Ranger decides, not this server.",
            "A service that is not configured offers no tools. `DISABLED_TOOLS` switches off single tools.",
            "A result is a JSON object. The tables below name its fields.",
            "An error is a sentence. When this server refuses a call the sentence ends with `refused[code]: text`: see [Notices and refusals](#codes). "
            "When a cluster service refuses, the sentence starts with its HTTP status, for example `HTTP 403: ...`.",
            "The descriptions below are the ones an AI client reads when it chooses a tool.",
            "Every tool has an example: the arguments of one call and what came back. It was made by running the tool's code against "
            "a made-up cluster (a database `sales`), so the fields and their nesting are what the server returns. The values are invented.",
        ],
        "always": "always",
        "set": "`{setting}` is set",
        "codes_title": "Notices and refusals",
        "codes_intro": [
            "A refusal fails the call: the error ends with `refused[code]: text`, after the words the MCP library puts in front (`Error executing tool <tool name>: `).",
            "A notice comes inside a result that was changed: `notices` holds `{code, text}` for each, and `notice` the texts as one string.",
            "A client goes by the code. The sentence is for the person who asked, and may be shown as it is.",
            "The `small_count` codes belong to the built-in result policy of that name and appear only where a site switches it on. "
            "A site's own policies bring their own codes.",
        ],
    },
    "labels": {"service": "Service", "tools": "Tools", "offered_when": "Offered when", "argument": "Argument", "type": "Type",
               "default": "Default", "required": "required", "about": "What it is", "no_arguments": "No arguments.",
               "field": "Result field", "holds": "Holds", "result": "Result", "code": "Code", "kind": "Kind", "meaning": "Meaning",
               "sentence": "Sentence", "refusal": "refusal", "notice": "notice", "described_to_clients": "",
               "example": "Example", "call": "Arguments:", "came_back": "Result:", "text_below": "(text, shown below)",
               "text_of": "`{field}`, the text:",
               "sample_record": "The record is a shortened sample of what the service gives. A real one has more fields."},
    "services": {"server": "Server", "impala": "Impala", "ranger": "Ranger", "atlas": "Atlas", "semantic_search": "Semantic Search"},
    "types": {"string": "string", "integer": "integer", "number": "number", "boolean": "boolean", "object": "object",
              "list": "list of {items}s", "any": "any"},
    "codes": {
        "query.single_statement": "More than one statement was sent. One statement at a time.",
        "query.read_only": "The statement would write, change or delete. Only statements that read are run.",
        "query.unreadable": "The statement cannot be read: a quote or a comment is not closed.",
        "query.timeout": "The query ran longer than `IMPALA_TIMEOUT_SECONDS` and Impala stopped it.",
        "server.rate_limited": "The user made more calls in one minute than `RATE_LIMIT_PER_MINUTE`. Any tool can answer this.",
        "small_count.below_minimum": "Fewer customers than the minimum meet the conditions. No rows are returned.",
        "small_count.suppressed": "Rows about fewer customers than the minimum were left out. The other rows are returned.",
        "small_count.detail": "The rows are about single customers, and this account may only see aggregates. No rows are returned.",
        "small_count.unverifiable": "The statement has a form in which the number of customers behind a row cannot be checked. It was not run.",
        "small_count.difference": "Held against an earlier result of the same user, this one would give away a group below the minimum. "
                                  "No rows are returned.",
        "small_count.whole": "Some groups are below the minimum, and the statement also asks for a total or a share from which "
                             "they could be worked out. No rows are returned.",
        "small_count.identifier_columns": "Columns that identify a customer were left out of the result.",
    },
}


# ── what the code says ──────────────────────────────────────────────────────────────────────
def settings_for(**more: str):
    """The server's settings with every service on. The pages do not depend on the settings of whoever runs this."""
    from cloudera_mcp.settings import Settings

    kept = dict(os.environ)
    os.environ.clear()
    os.environ.update({"CALLER_AUTH": "none", "DEV_USER": "docs", "BACKEND_AUTH": "basic", "BACKEND_USER": "docs",
                       "BACKEND_PASSWORD": "docs", "RANGER_URL": "https://ranger.example:6182", "ATLAS_URL": "https://atlas.example:31443", **more})
    try:
        return Settings()
    finally:
        os.environ.clear()
        os.environ.update(kept)


def tools() -> list[dict]:
    """Every tool the server can offer, read from the code: all four services on and no tool switched off."""
    from mcp.server.mcpserver import MCPServer

    from cloudera_mcp.tools import register

    server = MCPServer("cloudera-mcp")
    box = register(server, settings_for(), object(), object(), None, object(), None)   # stand-ins: registering asks nothing of them
    listed = []
    for tool in asyncio.run(server.list_tools()):
        record = tool.model_dump(mode="json", exclude_none=True)
        schema = record.get("input_schema") or record.get("inputSchema") or {}
        required = set(schema.get("required") or [])
        service = max((name for name, (prefix, _) in SERVICES.items() if record["name"].startswith(prefix)),
                      key=lambda name: len(SERVICES[name][0]))
        listed.append({"name": record["name"], "title": record.get("title") or "", "description": record.get("description") or "",
                       "service": service, "returns": box.returns[record["name"]],
                       "arguments": [{"name": name, "schema": spec, "required": name in required, "about": box.arguments[record["name"]].get(name, "")}
                                     for name, spec in (schema.get("properties") or {}).items()]})
    return listed


def example_cluster():
    spec = importlib.util.spec_from_file_location("docgen_example_cluster", HERE / "example_cluster.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def examples() -> dict[str, dict]:
    """One call of every tool and what it returned: the tool's own code, run against the made-up cluster."""
    from cloudera_mcp.auth.context import acting_as
    from cloudera_mcp.tools import register

    cluster = example_cluster()
    functions: dict = {}
    collecting = SimpleNamespace(tool=lambda **said: lambda fn: functions.setdefault(fn.__name__, fn))
    unrecorded = SimpleNamespace(call=lambda *args, **more: None)
    settings = settings_for(IMPALA_DATABASE=cluster.DATABASE, BACKEND_AUTH="kerberos", KRB_PRINCIPAL="mcpclient@EXAMPLE.COM",
                            KRB_KEYTAB="/opt/cloudera-mcp-chat/secrets/mcpclient.keytab")   # the usual way to run; the file is not opened
    register(collecting, settings, cluster.Impala(), cluster.Http(), None, cluster.Search(), unrecorded)

    async def every_call() -> dict:
        out = {}
        with acting_as(cluster.USER):
            for name, arguments in cluster.CALLS.items():
                if name in functions:
                    result = await functions[name](**arguments)
                    out[name] = {"arguments": arguments, "result": json.loads(json.dumps(result))}   # as it goes over the wire
        return out
    return {**{name: None for name in cluster.CALLS if name not in functions}, **asyncio.run(every_call())}


def unfit(listed: list[dict], shown: dict[str, dict | None]) -> list[str]:
    """What the examples lack or have too much of, against the tools."""
    problems = [f"{tool['name']} has no example" for tool in listed if tool["name"] not in shown]
    problems += [f"{name}: the server has no such tool" for name, example in shown.items() if example is None]
    for tool in listed:
        example = shown.get(tool["name"])
        if example and "*" not in tool["returns"]:
            problems += [f"{tool['name']}: the example returns `{field}`, which the tool does not say it returns"
                         for field in example["result"] if field not in tool["returns"]]
    return problems


def codes() -> dict[str, dict]:
    """Every code a client can meet, with the sentence that goes with it, and whether it is a refusal (the call fails)
    or a notice (inside a result). A refusal is a code some part of the server raises QueryRejected with."""
    from cloudera_mcp import messages

    source = "\n".join(path.read_text() for path in sorted(Path(messages.__file__).parent.rglob("*.py")))
    raised = set(re.findall(r'QueryRejected\([^()]*(?:\([^()]*\)[^()]*)*,\s*"([a-z0-9_.]+)"\)', source))
    return {code: {"sentence": text, "refusal": code in raised} for code, text in messages.DEFAULTS.items()}


def korean() -> dict:
    return tomllib.loads(KOREAN.read_text(encoding="utf-8"))


def missing(listed: list[dict], known: dict[str, dict], words: dict) -> list[str]:
    """What the Korean sentences lack or have too much of, against the code."""
    problems = []
    said = words.get("tools") or {}
    for tool in listed:
        entry = said.get(tool["name"])
        if not entry or not entry.get("summary"):
            problems.append(f"tools.{tool['name']}.summary is missing")
            continue
        about = entry.get("arguments") or {}
        named = [argument["name"] for argument in tool["arguments"]]
        problems += [f"tools.{tool['name']}.arguments.{name} is missing" for name in named if not about.get(name)]
        problems += [f"tools.{tool['name']}.arguments.{name}: the tool has no such argument" for name in about if name not in named]
        fields = entry.get("returns") or {}
        problems += [f"tools.{tool['name']}.returns.{field} is missing" for field in tool["returns"] if not fields.get(field)]
        problems += [f"tools.{tool['name']}.returns.{field}: the tool has no such field" for field in fields if field not in tool["returns"]]
    problems += [f"tools.{name}: the server has no such tool" for name in said if name not in {tool["name"] for tool in listed}]
    problems += [f'codes."{code}" is missing' for code in known if not (words.get("codes") or {}).get(code)]
    problems += [f'codes."{code}": the server has no such code' for code in words.get("codes") or {} if code not in known]
    for section, wanted in (("page", ENGLISH["page"]), ("labels", ENGLISH["labels"]), ("services", ENGLISH["services"]), ("types", ENGLISH["types"])):
        problems += [f"{section}.{key} is missing" for key in wanted if key not in (words.get(section) or {})]
    return problems


# ── writing a page ──────────────────────────────────────────────────────────────────────────
def plain(text: str) -> str:
    """Text as Markdown shows it unchanged: outside `code`, a * or a < would be read as markup."""
    parts = text.split("`")
    for index in range(0, len(parts), 2):
        parts[index] = parts[index].replace("*", "\\*").replace("<", "&lt;")
    return "`".join(parts)


def cell(text: str) -> str:
    return plain(" ".join(text.split())).replace("|", "\\|")


def prose(description: str) -> list[str]:
    """A description as Markdown: its paragraphs, and its indented lines (examples, lists in columns) kept as they are."""
    out, paragraph, block = [], [], []

    def close():
        if paragraph:
            out.extend([plain(" ".join(paragraph)), ""])
            paragraph.clear()
        if block:
            margin = min(len(line) - len(line.lstrip()) for line in block)
            out.extend(["```text", *[line[margin:] for line in block], "```", ""])
            block.clear()

    for line in description.splitlines():
        if not line.strip():
            close()
        elif line.startswith("  "):
            if paragraph:
                close()
            block.append(line.rstrip())
        else:
            if block:
                close()
            paragraph.append(line.strip())
    close()
    return out


def type_of(schema: dict, types: dict) -> str:
    choices = [choice for choice in schema.get("anyOf") or [] if choice.get("type") != "null"]
    if choices:
        return type_of(choices[0], types)
    if schema.get("type") == "array":
        return types["list"].format(items=type_of(schema.get("items") or {}, types))
    return types.get(schema.get("type") or "any", schema.get("type") or types["any"])


def table(header: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header), *["| " + " | ".join(row) + " |" for row in rows], ""]


def pretty(value, depth: int = 0, width: int = 110) -> str:
    """JSON laid out for reading: a list or an object that fits on a line stays on one."""
    flat = json.dumps(value, ensure_ascii=False)
    if not isinstance(value, (dict, list)) or not value or len(flat) + 2 * depth <= width:
        return flat
    pad, inner = "  " * depth, "  " * (depth + 1)
    if isinstance(value, dict):
        parts = [f"{inner}{json.dumps(key, ensure_ascii=False)}: {pretty(item, depth + 1, width)}" for key, item in value.items()]
        return "{\n" + ",\n".join(parts) + f"\n{pad}}}"
    return "[\n" + ",\n".join(f"{inner}{pretty(item, depth + 1, width)}" for item in value) + f"\n{pad}]"


def example(shown: dict, labels: dict, record: bool) -> list[str]:
    """An example as Markdown. A field that holds a text of several lines is shown after the result, as the text it is."""
    result = {field: labels["text_below"] if isinstance(value, str) and "\n" in value else value for field, value in shown["result"].items()}
    out = [f"**{labels['example']}**", "", labels["call"], "", "```json", pretty(shown["arguments"]), "```", "",
           labels["came_back"], "", "```json", pretty(result), "```", ""]
    for field, value in shown["result"].items():
        if result[field] is not value:
            out += [labels["text_of"].format(field=field), "", "```text", *value.split("\n"), "```", ""]
    return out + ([labels["sample_record"], ""] if record else [])


def render(language: str, listed: list[dict], known: dict[str, dict], words: dict, shown: dict[str, dict]) -> str:
    page, labels, said = words["page"], words["labels"], words.get("tools") or {}
    out = [f"<!-- Generated from the code by {SCRIPT}. Do not edit this page: change the tool (mcp/src/cloudera_mcp/tools/)"
           + (" or its Korean sentences (mcp/docgen/tools.ko.toml)" if language == "ko" else "") + ", then run the script. -->",
           "", f"# {page['title']}", "", f"{page['this_language']} | {page['other_language']}", "",
           page["count"].format(tools=len(listed)), "", *[f"- {line}" for line in page["intro"]], ""]
    by_service = {name: [tool for tool in listed if tool["service"] == name] for name in SERVICES}
    out += table([labels["service"], labels["tools"], labels["offered_when"]],
                 [[f"[{words['services'][name]}](#{name})", ", ".join(f"[`{tool['name']}`](#{tool['name']})" for tool in by_service[name]),
                   page["set"].format(setting=SERVICES[name][1]) if SERVICES[name][1] else page["always"]] for name in SERVICES])
    for name in SERVICES:
        out += [f'<a id="{name}"></a>', "", f"## {words['services'][name]}", ""]
        for tool in by_service[name]:
            entry = said.get(tool["name"]) or {}
            out += [f"### {tool['name']}", ""]
            if language == "en":
                out += [f"*{plain(tool['title'])}*", "", *prose(tool["description"])]
            else:
                out += [plain(entry["summary"]), ""]
            if tool["arguments"]:
                about = {argument["name"]: argument["about"] for argument in tool["arguments"]} if language == "en" else entry["arguments"]
                out += table([labels["argument"], labels["type"], labels["default"], labels["about"]],
                             [[f"`{argument['name']}`", type_of(argument["schema"], words["types"]),
                               labels["required"] if argument["required"] else f"`{json.dumps(argument['schema'].get('default'), ensure_ascii=False)}`",
                               cell(about[argument["name"]])] for argument in tool["arguments"]])
            else:
                out += [labels["no_arguments"], ""]
            fields = tool["returns"] if language == "en" else entry["returns"]
            if "*" in tool["returns"]:
                out += [f"**{labels['result']}**: {plain(fields['*'])}", ""]
            else:
                out += table([labels["field"], labels["holds"]], [[f"`{field}`", cell(fields[field])] for field in tool["returns"]])
            out += example(shown[tool["name"]], labels, "*" in tool["returns"])
            if language != "en":
                out += ["<details>", f"<summary>{labels['described_to_clients']}</summary>", "", f"*{plain(tool['title'])}*", "",
                        *prose(tool["description"]), "</details>", ""]
    out += ['<a id="codes"></a>', "", f"## {page['codes_title']}", "", *[f"- {line}" for line in page["codes_intro"]], ""]
    out += table([labels["code"], labels["kind"], labels["meaning"], labels["sentence"]],
                 [[f"`{code}`", labels["refusal"] if known[code]["refusal"] else labels["notice"], cell(words["codes"][code]),
                   cell(known[code]["sentence"])] for code in known])
    return "\n".join(out).rstrip("\n") + "\n"


def pages() -> dict[Path, str]:
    """The two pages as the code and the Korean sentences have them now."""
    listed, known, words, shown = tools(), codes(), korean(), examples()
    problems = missing(listed, known, words)
    if problems:
        raise SystemExit(f"{KOREAN.name} does not match the code:\n  " + "\n  ".join(problems))
    problems = unfit(listed, shown)
    if problems:
        raise SystemExit("example_cluster.py does not match the code:\n  " + "\n  ".join(problems))
    return {PAGES / "en" / "tools.md": render("en", listed, known, ENGLISH, shown),
            PAGES / "ko" / "tools.md": render("ko", listed, known, words, shown)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Write the tool reference from the code.")
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 when a page is not what the code says")
    args = parser.parse_args(argv)
    stale = []
    for path, text in pages().items():
        if path.exists() and path.read_text(encoding="utf-8") == text:
            continue
        stale.append(path)
        if not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path.relative_to(PAGES.parent)}")
    if args.check and stale:
        print("not what the code says: " + ", ".join(str(path.relative_to(PAGES.parent)) for path in stale) + f". Run: python {SCRIPT}")
        return 1
    if not stale:
        print("the tool reference is up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
