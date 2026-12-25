"""The pages people read link to each other and to files of the repository. Every such link leads somewhere:
a page that was moved or a heading that was renamed fails here, and not in front of a reader.

The pages are written in English and in Korean. The two languages of a page say the same things in the same order:
a paragraph, a row, a setting, a command or a number that only one of them has fails here."""
from __future__ import annotations

import hashlib
import re
import tomllib
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# README, CHANGELOG, SECURITY, CONTRIBUTING and mcp/README: x.md is English, x.ko.md Korean. The manual: docs/en, docs/ko
PAGES = sorted({*ROOT.glob("*.md"), *ROOT.glob("mcp/*.md"), *ROOT.glob("chat/*.md"), *ROOT.glob("docs/**/*.md")})
ENGLISH = [page for page in PAGES
           if page.parent.name == "en" or (page.parent in (ROOT, ROOT / "mcp") and not page.name.endswith(".ko.md"))]
GENERATED = "tools.md"   # made from the code in both languages: test_tool_reference.py keeps it
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"^```.*?^```", re.S | re.M)
HANGUL = re.compile(r"[\u3131-\u318e\uac00-\ud7a3]")


def prose(page: Path) -> str:
    """The page without its code: a link is not looked for in a fenced block or between backticks."""
    return re.sub(r"`[^`\n]*`", "", FENCE.sub("", page.read_text()))


def places(page: Path) -> set[str]:
    """Where a link can land in a page: an `<a id>` written there, or a heading, named the way GitHub names it."""
    text = FENCE.sub("", page.read_text())
    named = set(re.findall(r'<a id="([^"]+)"', text))
    for heading in re.findall(r"^#{1,6} +(.+?) *$", text, re.M):
        named.add(re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-"))
    return named


def lost_links(page: Path) -> list[str]:
    lost = []
    for target in LINK.findall(prose(page)):
        if re.match(r"[a-z][a-z0-9+.-]*:", target):   # https:, mailto:
            continue
        path, _, place = target.partition("#")
        file = (page.parent / path).resolve() if path else page
        if not file.exists():
            lost.append(f"{target}: no such file")
        elif place and file.suffix == ".md" and place not in places(file):
            lost.append(f"{target}: no such place in {file.name}")
    return lost


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_every_link_in_a_page_leads_somewhere(page):
    assert lost_links(page) == []


def test_a_link_to_nowhere_is_noticed(tmp_path):
    (tmp_path / "there.md").write_text('# There\n\n<a id="spot"></a>\n\n## 설치와 실행\n')
    page = tmp_path / "here.md"
    page.write_text("[a](there.md) [b](there.md#spot) [c](there.md#설치와-실행) [d](https://example.com/x) [e](#here)\n\n# Here\n\n"
                    "[f](gone.md) [g](there.md#elsewhere) `[h](code.md)`\n\n```\n[i](block.md)\n```\n")
    assert lost_links(page) == ["gone.md: no such file", "there.md#elsewhere: no such place in there.md"]


@pytest.mark.parametrize("language", ["en", "ko"])
def test_the_front_page_of_the_manual_lists_every_page(language):
    front = ROOT / "docs" / language / "README.md"
    linked = {target.partition("#")[0] for target in LINK.findall(prose(front))}
    assert {page.name for page in front.parent.glob("*.md")} - {"README.md"} <= linked


# ── two languages ─────────────────────────────────────────────────────────────────────────────

def in_korean(page: Path) -> Path:
    """The Korean page of an English one: docs/en/x.md has docs/ko/x.md, and anywhere else x.md has x.ko.md."""
    return page.parent.parent / "ko" / page.name if page.parent.name == "en" else page.with_suffix(".ko.md")


def blocks(page: Path) -> list[tuple[str, str, int]]:
    """A page as its blocks in order, each as (kind, text, line): a heading by its depth, a place by its name, a row of
    a table by its cells, an item of a list by its indent, a paragraph, and code line by line with its text."""
    found, code, running = [], False, False
    for number, line in enumerate(page.read_text().splitlines(), 1):
        bare = line.strip()
        if bare.startswith("```"):
            code, running = not code, False
            found.append(("code", bare if code else "```", number))
        elif code:
            found.append(("code", line, number))
        elif not bare or bare.startswith("<!--"):
            running = False
        else:
            if place := re.fullmatch(r'<a id="([^"]+)"></a>', bare):
                kind = f"place {place[1]}"
            elif heading := re.match(r"(#{1,6}) ", line):
                kind = f"heading {len(heading[1])}"
            elif bare.startswith("|"):
                kind = f"row of {len(re.findall(r'(?<!\\\\)[|]', bare)) - 1}"
            elif item := re.match(r"( *)(?:[-*]|\d+\.) ", line):
                kind = f"item at {len(item[1])}"
            elif running:
                continue   # the next line of a paragraph or of an item
            else:
                kind = "paragraph"
            found.append((kind, "", number))
            running = kind == "paragraph" or kind.startswith("item")
    return found


def differences(english: Path, korean: Path) -> list[str]:
    """Where the two languages of one page part: a block that one has and the other has not, a line of code that
    reads differently, and a name between backticks, a link or a number that only one of them has."""
    found = []
    ours, theirs = blocks(english), blocks(korean)
    for (kind, text, line), (other, other_text, other_line) in zip(ours, theirs):
        if kind != other:
            found.append(f"line {line} is a {kind} in English, line {other_line} a {other} in Korean")
            break
        if kind == "code" and text != other_text and not HANGUL.search(other_text):
            found.append(f"code, line {line}: {text!r} in English, {other_text!r} in Korean")
    else:
        if len(ours) != len(theirs):
            found.append(f"{len(ours)} blocks in English, {len(theirs)} in Korean")

    def names(page):
        return Counter(re.findall(r"`([^`\n]+)`", FENCE.sub("", page.read_text())))

    def leads(page):   # the same page in the other language counts as the same place
        return Counter(target.replace("/ko/", "/en/").replace(".ko.md", ".md") for target in LINK.findall(prose(page)))

    def figures(page):
        return Counter(re.findall(r"\d{2,}", LINK.sub("", prose(page))))

    said, said_in_korean = names(english), names(korean)
    untranslated = Counter({name: count for name, count in said_in_korean.items() if not HANGUL.search(name)})
    found += [f"`{name}` is in the Korean page {count} more times than in the English one" for name, count in sorted((untranslated - said).items())]
    if sum(said.values()) != sum(said_in_korean.values()):
        found.append(f"{sum(said.values())} names between backticks in English, {sum(said_in_korean.values())} in Korean")
    for what, count in (("a link to", leads), ("the number", figures)):
        one, other = count(english), count(korean)
        found += [f"{what} {item}: only in English" for item in sorted((one - other))]
        found += [f"{what} {item}: only in Korean" for item in sorted((other - one))]
    return found


def test_every_page_is_there_in_both_languages():
    korean = {*ROOT.glob("*.ko.md"), *ROOT.glob("mcp/*.ko.md"), *ROOT.glob("docs/ko/*.md")}
    assert korean == {in_korean(page) for page in ENGLISH}


@pytest.mark.parametrize("page", [page for page in ENGLISH if page.name != GENERATED], ids=lambda page: str(page.relative_to(ROOT)))
def test_the_two_languages_of_a_page_say_the_same(page):
    assert differences(page, in_korean(page)) == []


def test_a_page_that_says_less_in_one_language_is_noticed(tmp_path):
    english, korean = tmp_path / "page.md", tmp_path / "page.ko.md"
    korean.write_text("# 설정\n\n한도는 `LIMIT`이고 기본값은 300입니다.\n둘째 줄입니다.\n\n| 설정 | 뜻 |\n|---|---|\n| `LIMIT` | 한도 |\n\n"
                      "```bash\ncloudera-mcp --check      # 점검\ncloudera-mcp\n```\n\n- [설치](install.ko.md), `<아이디>`\n")
    same = ("# Settings\n\nThe limit is `LIMIT`, and its default is 300.\n\n| Setting | Meaning |\n|---|---|\n| `LIMIT` | the limit |\n\n"
            "```bash\ncloudera-mcp --check      # the check\ncloudera-mcp\n```\n\n- [Installing](install.md), `<user>`\n")
    english.write_text(same)
    assert differences(english, korean) == []

    english.write_text(same.replace("| `LIMIT` | the limit |\n", ""))
    assert differences(english, korean)[0] == "line 8 is a code in English, line 8 a row of 2 in Korean"
    english.write_text(same.replace("cloudera-mcp\n```", "cloudera-mcp --debug\n```"))
    assert differences(english, korean) == ["code, line 11: 'cloudera-mcp --debug' in English, 'cloudera-mcp' in Korean"]
    english.write_text(same.replace("is `LIMIT`, and its default is 300", "is `LIMITS`, and its default is 200"))
    assert differences(english, korean) == ["`LIMIT` is in the Korean page 1 more times than in the English one",
                                            "the number 200: only in English", "the number 300: only in Korean"]
    english.write_text(same.replace("install.md", "upgrade.md"))
    assert differences(english, korean) == ["a link to upgrade.md: only in English", "a link to install.md: only in Korean"]


def test_the_license_is_the_same_wherever_it_is_stated():
    """Apache License 2.0: the text at the top of the repository, the copy that goes into the package, and what the
    package says of itself."""
    text = (ROOT / "LICENSE").read_bytes()
    # the text as apache.org publishes it (LICENSE-2.0.txt), unchanged: the names are in NOTICE
    assert hashlib.sha256(text).hexdigest() == "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
    assert (ROOT / "mcp" / "LICENSE").read_bytes() == text
    project = tomllib.loads((ROOT / "mcp" / "pyproject.toml").read_text())["project"]
    assert (project["license"], project["license-files"]) == ("Apache-2.0", ["LICENSE", "NOTICE"])
    holders = {(ROOT / folder / "NOTICE").read_text().splitlines()[1] for folder in (".", "mcp")}
    assert len(holders) == 1 and holders.pop().startswith("Copyright ")
