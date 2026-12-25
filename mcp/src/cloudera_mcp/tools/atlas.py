"""Atlas: the catalog (entities, classifications, lineage), the business glossary, and the ontology document."""
from __future__ import annotations

import datetime
from typing import Any

from .. import ontology
from ..auth.context import require_user
from ..sql.guard import check_identifier
from .toolbox import clamp, guid as check_guid, name, run


def entity_summary(entity: dict) -> dict:
    attrs = entity.get("attributes") or {}
    return {
        "guid": entity.get("guid"),
        "type": entity.get("typeName"),
        "name": attrs.get("name") or entity.get("displayText"),
        "qualified_name": attrs.get("qualifiedName"),
        "status": entity.get("status"),
        "classifications": entity.get("classificationNames") or [],
        "terms": entity.get("meaningNames") or [],
    }


def _when(milliseconds) -> str | None:
    try:
        return datetime.datetime.fromtimestamp(int(milliseconds) / 1000, datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def register(box, http, impala) -> None:
    settings = box.settings

    def atlas(method: str, path: str, params: dict | None = None, body=None) -> Any:
        return http.request(method, settings.atlas_url, f"api/atlas/{path}", require_user(), params, body)

    def find_table(table: str, database: str) -> dict:
        """The Atlas entity of a table, whichever type it was registered as (an Iceberg table is not a hive_table).
        A table's qualified name is database.table@cluster; the cluster part differs by site, so it is matched by its start."""
        db = check_identifier(database or settings.impala_database, "database")
        start = f"{db}.{check_identifier(table, 'table')}@".lower()
        for type_name in settings.ontology_table_types:
            body = {"typeName": type_name, "limit": 5, "excludeDeletedEntities": True,
                    "entityFilters": {"attributeName": "qualifiedName", "operator": "startsWith", "attributeValue": start}}
            found = (atlas("POST", "v2/search/basic", None, body) or {}).get("entities") or []
            if found:
                return found[0]
        raise ValueError(f"Atlas has no table {db}.{table} (looked for: {', '.join(settings.ontology_table_types)})")

    def guid_of(guid: str, table: str, database: str) -> str:
        if guid:
            return check_guid(guid)
        if not table:
            raise ValueError("give guid, or table (and database)")
        return find_table(table, database)["guid"]

    ontology_cache = ontology.OntologyCache(settings.ontology_cache_seconds)

    @box.tool("Get the business ontology", arguments={
        "database": "the database to describe; the configured one when empty",
        "include_provenance": "keep the lines of a term's definition that say where it comes from (source, evidence)",
        "refresh": "read Atlas again now instead of using the kept document",
    }, returns={
        "database": "the database the document describes",
        "glossaries": "names of the glossaries that were used",
        "tables": "how many tables the document describes",
        "columns": "how many columns",
        "terms": "how many glossary terms",
        "codes": "how many code values (from ONTOLOGY_CODE_TABLE)",
        "restricted_tables": "how many tables carry a classification the site marks as restricted",
        "ontology": "the document itself, as text"})
    async def atlas_get_ontology(database: str = "", include_provenance: bool = False, refresh: bool = False) -> dict:
        """Return the business ontology of a database from Atlas as one document: every table and column with
        its description, classifications and linked glossary terms, and the business glossary (concepts, metrics
        with formulas and filters, rules, period expressions, synonyms).

        Call this FIRST, before writing SQL for any business question, and build the SQL from these definitions
        rather than from column names alone. Defaults to the configured database. The document is kept for a
        short time; `refresh` reads Atlas again now (use it right after the glossary or the tables changed).
        """
        db = check_identifier(database or settings.impala_database, "database")
        user = require_user()
        if refresh:
            ontology_cache.clear()  # for every account: a change in Atlas concerns all of them

        def build():
            code_rows = None
            if settings.ontology_code_table and impala is not None:
                table, _, cols = settings.ontology_code_table.partition(":")
                names = [check_identifier(c.strip(), "column") for c in cols.split(",")]
                if len(names) != 5:
                    raise ValueError("ONTOLOGY_CODE_TABLE must be table:group_id,group_name,code,name,sort")
                gid, gname, code, label, sort = names
                statement = (f"SELECT `{gid}`, `{gname}`, `{code}`, `{label}` FROM `{db}`.`{check_identifier(table, 'table')}` "
                             f"ORDER BY `{gid}`, `{sort}`, `{code}`")
                try:
                    code_rows = impala.run(user, statement, 5000)["rows"]
                except Exception:  # the user may not be allowed to read the code table; the rest is still useful
                    code_rows = None
            return ontology.fetch(atlas, db, settings.ontology_glossaries, settings.ontology_table_types,
                                  include_provenance, settings.ontology_exclude_tables, code_rows,
                                  settings.ontology_restricted_classifications, settings.ontology_hidden_classification_prefixes)
        return await run(ontology_cache.get, (user, db, include_provenance), build)

    @box.tool("Search the Atlas catalog", arguments={
        "query": "free text to look for",
        "type_name": "an entity type, for example iceberg_table",
        "classification": "a classification (tag) the entities carry",
        "limit": "the most entities to return (1 to 200)",
        "offset": "where to start, for the next page",
    }, returns={
        "approximate_count": "about how many entities match, as Atlas estimates it",
        "entities": "one summary per entity: guid, type, name, qualified_name, status, classifications, terms"})
    async def atlas_search_entities(query: str = "", type_name: str = "", classification: str = "", limit: int = 25,
                                    offset: int = 0) -> dict:
        """Search the Atlas catalog. Give a free-text query, an entity type, a classification (tag), or a combination.

        Tables are hive_table or iceberg_table (an Iceberg table is not a hive_table), columns hive_column or
        iceberg_column. To work with one table whose name is known, atlas_get_entity, atlas_get_lineage and
        atlas_get_entity_audit take `table` directly."""
        if not (query or type_name or classification):
            raise ValueError("give at least one of query, type_name, classification")
        body = {"query": query or None, "typeName": type_name or None, "classification": classification or None,
                "limit": clamp(limit, 1, 200), "offset": max(0, int(offset)), "excludeDeletedEntities": True}
        data = await run(atlas, "POST", "v2/search/basic", None, body) or {}
        return {"approximate_count": data.get("approximateCount"),
                "entities": [entity_summary(e) for e in data.get("entities") or []]}

    @box.tool("Get an Atlas entity", arguments={
        "guid": "the entity's guid",
        "type_name": "the entity's type, for example hive_table; goes with qualified_name",
        "qualified_name": "the entity's qualified name, for example db.table@cluster; goes with type_name",
        "table": "a table's name, in place of a guid",
        "database": "the table's database; the configured one when empty",
    }, returns={
        "*": "Atlas's own record of the entity, as Atlas gives it: guid, typeName, status, attributes, classifications, "
             "meanings (glossary terms), relationshipAttributes and the rest"})
    async def atlas_get_entity(guid: str = "", type_name: str = "", qualified_name: str = "", table: str = "",
                               database: str = "") -> dict:
        """Return an Atlas entity with its attributes, classifications and glossary terms.

        Look it up by guid; by `table` (and `database`, which defaults to the configured one); or by type_name plus
        qualified_name (for example hive_table and db.table@cluster).
        """
        if type_name and qualified_name and not guid:
            data = await run(atlas, "GET", f"v2/entity/uniqueAttribute/type/{name(type_name, 'type name')}",
                             {"attr:qualifiedName": qualified_name, "minExtInfo": "true"})
        elif guid or table:
            found = await run(guid_of, guid, table, database)
            data = await run(atlas, "GET", f"v2/entity/guid/{found}", {"minExtInfo": "true"})
        else:
            raise ValueError("give guid, or table, or type_name and qualified_name")
        return (data or {}).get("entity") or {}

    @box.tool("Get the lineage of an Atlas entity", arguments={
        "guid": "the entity's guid",
        "direction": "INPUT (where the data comes from), OUTPUT (where it goes) or BOTH",
        "depth": "how many steps to follow (1 to 10)",
        "table": "a table's name, in place of a guid",
        "database": "the table's database; the configured one when empty",
    }, returns={
        "base_guid": "the entity the graph was drawn from",
        "entities": "the entities in the graph by guid, each a summary: guid, type, name, qualified_name, status, "
                    "classifications, terms",
        "relations": "the edges of the graph: {from, to}, both guids"})
    async def atlas_get_lineage(guid: str = "", direction: str = "BOTH", depth: int = 3, table: str = "",
                                database: str = "") -> dict:
        """Return the lineage graph of an Atlas entity: where its data comes from (INPUT), where it goes (OUTPUT),
        or BOTH. Name the entity by guid, or a table by `table` (and `database`)."""
        direction = direction.upper()
        if direction not in {"INPUT", "OUTPUT", "BOTH"}:
            raise ValueError("direction must be INPUT, OUTPUT or BOTH")
        found = await run(guid_of, guid, table, database)
        data = await run(atlas, "GET", f"v2/lineage/{found}",
                         {"direction": direction, "depth": clamp(depth, 1, 10)}) or {}
        entities = data.get("guidEntityMap") or {}
        return {"base_guid": data.get("baseEntityGuid"),
                "entities": {g: entity_summary(e) for g, e in entities.items()},
                "relations": [{"from": r.get("fromEntityId"), "to": r.get("toEntityId")}
                              for r in data.get("relations") or []]}

    @box.tool("Get the change history of an Atlas entity", arguments={
        "guid": "the entity's guid",
        "table": "a table's name, in place of a guid",
        "database": "the table's database; the configured one when empty",
        "limit": "the most changes to return (1 to 200)",
    }, returns={
        "guid": "the entity",
        "events": "one object per change, newest first: time (UTC), user, action, details (the first 500 characters)"})
    async def atlas_get_entity_audit(guid: str = "", table: str = "", database: str = "", limit: int = 25) -> dict:
        """Return what was changed on an Atlas entity, by whom and when, newest first: classifications (tags) added
        or removed, attributes and business metadata updated, glossary terms assigned.

        Name the entity by guid, or a table by `table` (and `database`).
        """
        found = await run(guid_of, guid, table, database)
        data = await run(atlas, "GET", f"v2/entity/{found}/audit", {"count": clamp(limit, 1, 200)})
        return {"guid": found, "events": [{"time": _when(e.get("timestamp")), "user": e.get("user"), "action": e.get("action"),
                                            "details": (e.get("details") or "")[:500] or None} for e in data or []]}

    @box.tool("List Atlas classifications", returns={"classifications": "names of the classification types, sorted"})
    async def atlas_list_classifications() -> dict:
        """List the classification (tag) types defined in Atlas."""
        data = await run(atlas, "GET", "v2/types/typedefs/headers", {"type": "classification"})
        return {"classifications": sorted(h.get("name") for h in data or [])}

    @box.tool("List Atlas glossaries", returns={
        "glossaries": "one object per glossary: guid, name, description, terms (how many)"})
    async def atlas_list_glossaries() -> dict:
        """List Atlas business glossaries with their term counts."""
        data = await run(atlas, "GET", "v2/glossary")
        return {"glossaries": [{"guid": g.get("guid"), "name": g.get("name"),
                                "description": g.get("shortDescription"), "terms": len(g.get("terms") or [])}
                               for g in data or []]}

    @box.tool("List the terms of an Atlas glossary", arguments={
        "glossary_guid": "the glossary's guid, from atlas_list_glossaries",
        "limit": "the most terms to return (1 to 500)",
        "offset": "where to start, for the next page",
    }, returns={
        "terms": "one object per term: guid, name, description, assigned_entities (how many)"})
    async def atlas_list_glossary_terms(glossary_guid: str, limit: int = 100, offset: int = 0) -> dict:
        """List the terms of an Atlas glossary."""
        data = await run(atlas, "GET", f"v2/glossary/{check_guid(glossary_guid)}/terms",
                         {"limit": clamp(limit, 1, 500), "offset": max(0, int(offset)), "sort": "ASC"})
        return {"terms": [{"guid": t.get("guid"), "name": t.get("name"), "description": t.get("shortDescription"),
                           "assigned_entities": len(t.get("assignedEntities") or [])} for t in data or []]}

    @box.tool("Get an Atlas glossary term", arguments={
        "term_guid": "the term's guid, from atlas_list_glossary_terms",
    }, returns={
        "guid": "the term",
        "name": "its name",
        "qualified_name": "its name with the glossary, name@glossary",
        "description": "the short description",
        "definition": "the long description: the full definition",
        "categories": "names of the categories the term is in",
        "classifications": "names of the classifications on the term",
        "related": "names of related terms by kind (synonyms, antonyms, seeAlso, preferredTerms, replacedBy, classifies, "
                   "isA); only the kinds that have any",
        "assigned_entities": "up to 100 of the tables and columns the term is assigned to: guid, type, name",
        "assigned_total": "how many it is assigned to in all"})
    async def atlas_get_glossary_term(term_guid: str) -> dict:
        """Return one glossary term in full: its definition, the categories it is in, the terms related to it, and
        the tables and columns it is assigned to (up to 100)."""
        term = await run(atlas, "GET", f"v2/glossary/term/{check_guid(term_guid)}") or {}
        related = {kind: [r.get("displayText") for r in term.get(kind) or []]
                   for kind in ("synonyms", "antonyms", "seeAlso", "preferredTerms", "replacedBy", "classifies", "isA") if term.get(kind)}
        assigned = term.get("assignedEntities") or []
        return {"guid": term.get("guid"), "name": term.get("name"), "qualified_name": term.get("qualifiedName"),
                "description": term.get("shortDescription"), "definition": term.get("longDescription"),
                "categories": [c.get("displayText") for c in term.get("categories") or []],
                "classifications": [c.get("typeName") for c in term.get("classifications") or []],
                "related": related,
                "assigned_entities": [{"guid": e.get("guid"), "type": e.get("typeName"), "name": e.get("displayText")} for e in assigned[:100]],
                "assigned_total": len(assigned)}
