"""Build one compact ontology document from Atlas: the tables and columns of a database, and the business
glossary (concepts, metrics, rules, period expressions) with the columns each term is linked to.

Everything is fetched as the calling user, so the document contains only what that user may see in Atlas.
"""
from __future__ import annotations

import logging
import threading
import time

PROVENANCE_PREFIXES = ("출처:", "근거 문장:", "source:", "evidence:")

log = logging.getLogger("cloudera_mcp.ontology")


def _first(*values) -> str:
    for value in values:
        if value:
            return str(value).strip()
    return ""


def _describe(attrs: dict) -> str:
    """Atlas keeps the database comment (`comment`) and an editable `description`. Corrections are made in the
    description, so when the two differ both are shown, the description last."""
    comment, description = _first(attrs.get("comment")), _first(attrs.get("description"))
    if not description or description == comment or description in comment:
        return comment
    if not comment or comment in description:
        return description
    return f"{comment} / {description}"


def _term_block(term: dict, include_provenance: bool) -> str:
    lines = [f"- **{term.get('name')}**: {_first(term.get('shortDescription'))}"]
    for raw in (term.get("longDescription") or "").splitlines():
        line = raw.strip()
        if not line or (not include_provenance and line.lower().startswith(PROVENANCE_PREFIXES)):
            continue
        lines.append(f"  - {line}")
    for key, label in (("synonyms", "동의어(용어)"), ("isA", "상위 개념"), ("seeAlso", "관련 용어"), ("antonyms", "반의어")):
        names = [r.get("displayText") for r in term.get(key) or [] if r.get("displayText")]
        if names:
            lines.append(f"  - {label}: {', '.join(names)}")
    return "\n".join(lines)


def fetch(atlas, database: str, glossary_names: list[str], table_types: list[str], include_provenance: bool = False,
          exclude_tables: list[str] | None = None, code_rows: list[list] | None = None,
          restricted_classifications: list[str] | None = None, hidden_tag_prefixes: list[str] | None = None) -> dict:
    """`atlas(method, path, params=None, body=None)` performs one Atlas v2 call as the current user."""
    # ── glossary ────────────────────────────────────────────────────────────────────────────
    wanted = {name.lower() for name in glossary_names}
    # A glossary is selected by its display name or by its Atlas identifier, which survives a rename.
    glossaries = [g for g in atlas("GET", "v2/glossary") or []
                  if not wanted or {(g.get("name") or "").lower(), (g.get("qualifiedName") or "").lower()} & wanted]
    found = {key.lower() for g in glossaries for key in (g.get("name"), g.get("qualifiedName")) if key}
    if wanted - found:
        log.warning("configured glossaries not found in Atlas: %s", ", ".join(sorted(wanted - found)))
    selected_terms: set[str] = set()
    sections: list[str] = []
    term_count = 0
    used_glossaries: list[str] = []
    for header in glossaries:
        detail = atlas("GET", f"v2/glossary/{header['guid']}/detailed") or {}
        terms = detail.get("termInfo") or {}
        if not terms:
            continue
        selected_terms.update(terms)
        used_glossaries.append(detail.get("name") or header.get("name"))
        category_of: dict[str, str] = {}
        order: list[str] = []
        for category in (detail.get("categoryInfo") or {}).values():
            order.append(category.get("name"))
            for ref in category.get("terms") or []:
                category_of.setdefault(ref.get("termGuid"), category.get("name"))
        grouped: dict[str, list[dict]] = {}
        for guid, term in terms.items():
            grouped.setdefault(category_of.get(guid) or "기타", []).append(term)
        description = _first(detail.get("shortDescription"), detail.get("longDescription"))
        sections.append(f"## 용어집: {used_glossaries[-1]}" + (f"\n{description}" if description else ""))
        for name in [c for c in order if c in grouped] + [c for c in grouped if c not in order]:
            items = sorted(grouped[name], key=lambda t: t.get("name") or "")
            term_count += len(items)
            sections.append(f"### {name} ({len(items)})\n" + "\n".join(_term_block(t, include_provenance) for t in items))

    # ── tables and columns ──────────────────────────────────────────────────────────────────
    excluded = {name.lower() for name in exclude_tables or []}
    headers: dict[str, dict] = {}
    for type_name in table_types:
        body = {"typeName": type_name, "limit": 500, "excludeDeletedEntities": True,
                "entityFilters": {"attributeName": "qualifiedName", "operator": "startsWith", "attributeValue": f"{database}."}}
        for entity in (atlas("POST", "v2/search/basic", None, body) or {}).get("entities") or []:
            headers.setdefault(entity["guid"], entity)
    guids = list(headers)
    tables: list[tuple[str, str]] = []
    restricted = {name.lower() for name in restricted_classifications or []}
    hidden = tuple(prefix.lower() for prefix in hidden_tag_prefixes or [] if prefix) or ("\0",)
    restricted_count = 0
    column_count = 0
    for start in range(0, len(guids), 20):
        data = atlas("GET", "v2/entity/bulk", {"guid": guids[start:start + 20]}) or {}
        referred = data.get("referredEntities") or {}
        for entity in data.get("entities") or []:
            attrs = entity.get("attributes") or {}
            if (attrs.get("name") or "").lower() in excluded:
                continue
            tags = [c.get("typeName") for c in entity.get("classifications") or []]
            shown_tags = [t for t in tags if not t.lower().startswith(hidden)]
            title = f"### {database}.{attrs.get('name')}" + (f" [분류: {', '.join(shown_tags)}]" if shown_tags else "")
            lines = [title, _describe(attrs)]
            if restricted & {t.lower() for t in tags}:
                # Known to exist, but not to be used: say so and leave the columns out.
                lines.append("**사용 금지: 승인되지 않은 자료입니다. 조회와 분석에 사용하지 않습니다.**")
                tables.append((attrs.get("name") or "", "\n".join(line for line in lines if line)))
                restricted_count += 1
                continue
            columns = [referred[c["guid"]] for c in attrs.get("columns") or [] if c.get("guid") in referred]
            columns.sort(key=lambda c: (c.get("attributes") or {}).get("position") or 0)
            for column in columns:
                if column.get("status") == "DELETED":
                    continue
                ca = column.get("attributes") or {}
                extra = []
                col_tags = [c.get("typeName") for c in column.get("classifications") or [] if not (c.get("typeName") or "").lower().startswith(hidden)]
                if col_tags:
                    extra.append("분류: " + ", ".join(col_tags))
                meanings = [m.get("displayText") for m in (column.get("relationshipAttributes") or {}).get("meanings") or []
                            if m.get("displayText") and m.get("relationshipStatus", "ACTIVE") == "ACTIVE"
                            # with glossaries chosen, a term of another glossary linked to the column is left out
                            and (not wanted or not m.get("guid") or m["guid"] in selected_terms)]
                if meanings:
                    extra.append("용어: " + ", ".join(sorted(set(meanings))))
                comment = _describe(ca)
                lines.append(f"- `{ca.get('name')}` {ca.get('type')}" + (f": {comment}" if comment else "")
                             + (f" ({'; '.join(extra)})" if extra else ""))
                column_count += 1
            tables.append((attrs.get("name") or "", "\n".join(line for line in lines if line)))
    tables.sort()
    if tables:
        sections.insert(0, f"## 테이블과 컬럼: {database} ({len(tables)}개 테이블)\n\n" + "\n\n".join(text for _, text in tables))

    # ── code values (from the code table in the data, not from Atlas) ────────────────────────
    code_count = 0
    if code_rows:
        groups: dict[str, list[str]] = {}
        titles: dict[str, str] = {}
        for group_id, group_name, code, name in code_rows:
            titles[group_id] = group_name
            groups.setdefault(group_id, []).append(f"{code}={name}")
            code_count += 1
        lines = [f"- {gid} ({titles[gid]}): {', '.join(values)}" for gid, values in groups.items()]
        position = 1 if tables else 0
        sections.insert(position, "## 공통코드 값 (코드 컬럼의 값과 한글명)\n" + "\n".join(lines))

    return {"database": database, "glossaries": used_glossaries, "tables": len(tables), "columns": column_count,
            "terms": term_count, "codes": code_count, "restricted_tables": restricted_count, "ontology": "\n\n".join(sections)}


class OntologyCache:
    """Per-user cache: Atlas visibility differs between users, so documents are never shared across them."""

    def __init__(self, ttl_seconds: int):
        self.ttl = ttl_seconds
        self._items: dict[tuple, tuple[float, dict]] = {}
        self._lock = threading.Lock()

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def get(self, key: tuple, build) -> dict:
        now = time.monotonic()
        with self._lock:
            hit = self._items.get(key)
        if hit and hit[0] > now:
            return hit[1]
        value = build()
        if self.ttl > 0:
            with self._lock:
                self._items[key] = (now + self.ttl, value)
        return value
