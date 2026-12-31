"""Reading and rewriting a settings file (KEY=VALUE lines) so that what a person wrote in it stays.

The wizard changes the lines of the settings it asked about and leaves every other line as it found it: comments,
the order, and settings somebody set by hand.
"""
from __future__ import annotations

import re

from ..settings import env_value

# A line that sets a name, or a commented-out one that would (`# NAME=value`, as the example file writes them).
# A line that sets a name is taken as the server takes it (settings.load_env_file): spaces may come before the name and
# around the `=`. A commented-out one only in the example file's own form, so that a sentence in a comment is not one.
LINE = re.compile(r"^(?:(?P<off>#\s?)|\s*)(?P<name>[A-Z][A-Z0-9_]*)(?(off)|\s*)=(?P<rest>.*)$")
ADDED = "# Added by cloudera-mcp setup"


def names(text: str) -> set[str]:
    """Every setting the file has a line for, switched on or commented out."""
    return {found["name"] for found in map(LINE.match, text.splitlines()) if found}


def values(text: str) -> dict[str, str]:
    """What the file sets, read the way the server reads it: the first line for a name counts."""
    read: dict[str, str] = {}
    for found in map(LINE.match, text.splitlines()):
        if found and not found["off"]:
            read.setdefault(found["name"], env_value(found["rest"]))
    return read


def written(value: str) -> str:
    """A value as a line carries it. One that a reader would cut short (a ` #`, a space at either end, a leading
    quote) goes between quotes."""
    if value == env_value(value) and value[:1] not in ("'", '"'):
        return value
    quote = "'" if '"' in value else '"'
    if quote in value:
        raise ValueError(f"a value with both kinds of quote cannot be written in a settings file: {value!r}")
    return f"{quote}{value}{quote}"


def _comment(rest: str) -> str:
    """The comment that follows a value on its line, or nothing."""
    text = rest.strip()
    if text[:1] in ("'", '"'):
        end = text.find(text[0], 1)
        text = text[end + 1:] if end > 0 else ""
    found = re.search(r"(^|\s)(#.*)$", text)
    return found.group(2) if found else ""


def rewrite(text: str, changes: dict[str, str | None]) -> str:
    """The file with each name in `changes` set to its value, or switched off (commented out) where the value is None.

    A name is set on the line that sets it now, or else on its commented-out line, so it stays where the file explains
    it. A name the file has no line for is added at the end."""
    lines = text.splitlines()
    place: dict[str, int] = {}            # the line each name is set on: the first that is on, or else the first that is off
    for at, found in enumerate(map(LINE.match, lines)):
        if found and found["name"] in changes and (found["name"] not in place or (not found["off"] and LINE.match(lines[place[found["name"]]])["off"])):
            place[found["name"]] = at
    for at, found in enumerate(map(LINE.match, lines)):
        if not found or found["name"] not in changes:
            continue
        name, value = found["name"], changes[found["name"]]
        if value is not None and place[name] == at:
            comment = _comment(found["rest"])
            lines[at] = f"{name}={written(value)}" + (f"   {comment}" if comment else "")
        elif not found["off"]:            # switched off, or a second line for a name that is set elsewhere
            lines[at] = "# " + lines[at].lstrip()
    added = [f"{name}={written(value)}" for name, value in changes.items() if value is not None and name not in place]
    if added:
        if ADDED not in lines:
            lines += ([""] if lines and lines[-1].strip() else []) + [ADDED]
        lines += added
    return "\n".join(lines) + "\n"
