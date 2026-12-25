"""Semantic Search (OpenSearch), through Knox as the calling user (see clients/semantic_search.py)."""
from __future__ import annotations

import fnmatch

from ..clients.semantic_search import check_index, fields_of, hits_of
from ..errors import UpstreamError
from .toolbox import clamp, name, run


def register(box, search) -> None:
    settings = box.settings

    def query_of(query) -> dict:
        if not isinstance(query, dict) or not query:
            raise ValueError('query must be an OpenSearch query object, for example {"match": {"content": "..."}}')
        return query

    def visible(index_name) -> bool:
        return bool(index_name) and not str(index_name).startswith(".")   # the cluster's own bookkeeping is left out

    def kept_out(index_name, asked: str) -> bool:
        """An index the site keeps out of lists (SEMANTIC_SEARCH_HIDDEN_INDICES), unless the caller asked for it by its
        own name. Only what a wildcard turns up is left out: this keeps lists short, it does not decide who may read."""
        if index_name in asked.split(","):
            return False
        return any(fnmatch.fnmatchcase(index_name, pattern) for pattern in settings.semantic_search_hidden_indices)

    @box.tool("List Semantic Search indices", arguments={
        "pattern": 'an index name, a pattern with * (for example "docs-*"), or several separated by commas',
        "limit": "the most indices to return (1 to 500)",
    }, returns={
        "indices": "one object per index: index (its name), documents (the size of the index, not how many of them the "
                   "user may read; null when the user may not see index statistics)",
        "total": "how many indices match",
        "truncated": "true when there are more than were returned",
        "hidden": "only when the site keeps some out of lists (SEMANTIC_SEARCH_HIDDEN_INDICES): how many were left out"})
    async def semantic_search_list_indices(pattern: str = "*", limit: int = 100) -> dict:
        """List the Semantic Search (OpenSearch) indices whose name matches a pattern, with their document counts.

        `pattern` is a name with * (for example "docs-*"). Being listed does not mean the calling user may read an
        index: Ranger decides that when they search. `documents` is the size of the index, not how many of them
        the user may read; semantic_search_count_documents gives that. `hidden` counts the indices this site keeps out of
        lists (its own logs, for example); they are not documents to search.
        """
        names = check_index(pattern)
        data = await run(search.request, "GET", f"_resolve/index/{names}")
        matched = sorted(i.get("name") for i in (data or {}).get("indices") or [] if visible(i.get("name")))
        found = [index_name for index_name in matched if not kept_out(index_name, names)]
        try:
            counted = ((await run(search.request, "GET", f"{names}/_stats/docs")) or {}).get("indices") or {}
        except UpstreamError:
            counted = {}   # counting takes a right the user may lack; the names are still worth having
        shown = found[:clamp(limit, 1, 500)]
        listed = {"indices": [{"index": index_name, "documents": (((counted.get(index_name) or {}).get("primaries") or {}).get("docs") or {}).get("count")}
                              for index_name in shown],
                  "total": len(found), "truncated": len(found) > len(shown)}
        if len(matched) > len(found):
            listed["hidden"] = len(matched) - len(found)
        return listed

    @box.tool("Describe a Semantic Search index", arguments={
        "index": "an index name, a pattern with *, or several separated by commas",
    }, returns={
        "indices": "up to 20 indices, each with index (its name) and fields: name and type per field, and for a vector "
                   "field vector (true), dimension and model_id where the index sets them",
        "total": "how many indices match",
        "truncated": "true when more than 20 match"})
    async def semantic_search_describe_index(index: str) -> dict:
        """Describe the fields of a Semantic Search index: name and type, and for a vector field its dimension.

        Read this before writing a query: a keyword query goes to a text field, a semantic (neural) query to a
        vector field.
        """
        names = check_index(index)
        data = await run(search.request, "GET", f"{names}/_mapping")
        found = [(index_name, body) for index_name, body in sorted((data or {}).items())
                 if visible(index_name) and not kept_out(index_name, names)]
        return {"indices": [{"index": index_name, "fields": fields_of((body or {}).get("mappings") or {})} for index_name, body in found[:20]],
                "total": len(found), "truncated": len(found) > 20}

    @box.tool("Search documents in Semantic Search", arguments={
        "index": "the index to search: a name, a pattern with *, or several separated by commas",
        "query": 'what goes under "query" in an OpenSearch search body',
        "limit": "how many documents come back; the server caps it",
        "fields": "which fields of each document come back; all of them when left out",
    }, returns={
        "total": "how many documents match, as far as OpenSearch counted",
        "total_is_lower_bound": "true when OpenSearch stopped counting: there are at least `total`",
        "duration_ms": "how long the search took, in milliseconds",
        "timed_out": "true when the search ran out of time and returned what it had",
        "hits": "the documents, best match first: index, id, score, source (the document's fields, without embeddings)"})
    async def semantic_search_query_documents(index: str, query: dict, limit: int = 10, fields: list[str] | None = None) -> dict:
        """Search the documents of a Semantic Search index with an OpenSearch query, as the calling user.

        Ranger decides which indices and which documents the user may read. `query` is what goes under "query"
        in a search body:
          {"match": {"content": "annual leave"}}                                   keyword search
          {"neural": {"embedding": {"query_text": "annual leave", "k": 10}}}       semantic search on a vector field
          {"hybrid": {"queries": [{"match": {...}}, {"neural": {...}}]}}           both together
        A neural query also needs "model_id" unless the index sets a default model. A hybrid query needs a search
        pipeline set as the default of the index. `limit` is how many documents come back, `fields` what comes back
        of each. Embeddings are left out of the result.
        """
        # "timeout" lets a search that runs long come back with what it has (timed_out: true) instead of holding the call
        body: dict = {"query": query_of(query), "size": clamp(limit, 1, settings.semantic_search_max_hits),
                      "timeout": f"{settings.http_timeout_seconds}s"}
        if fields:
            body["_source"] = [name(field, "field") for field in fields]
        return hits_of(await run(search.request, "POST", f"{check_index(index)}/_search", None, body))

    @box.tool("Count documents in Semantic Search", arguments={
        "index": "the index to count in: a name, a pattern with *, or several separated by commas",
        "query": "an OpenSearch query, as in semantic_search_query_documents; every document when left out",
    }, returns={
        "index": "the index, as it was asked for",
        "count": "how many documents match, of those the user may read"})
    async def semantic_search_count_documents(index: str, query: dict | None = None) -> dict:
        """Count the documents of a Semantic Search index that match an OpenSearch query; all of them without one."""
        body = {"query": query_of(query) if query is not None else {"match_all": {}}}
        data = await run(search.request, "POST", f"{check_index(index)}/_count", None, body)
        return {"index": index, "count": (data or {}).get("count")}
