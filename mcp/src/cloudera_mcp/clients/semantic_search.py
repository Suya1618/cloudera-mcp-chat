"""Cloudera Semantic Search (OpenSearch), reached through Knox as the calling user.

Impala, Ranger and Atlas let a registered proxy account act for a user, so this server calls them with its own
identity and names the user (`doAs`). Semantic Search lets only Knox do that and has no place to register a second
account. So here the credential the caller presented goes to Knox, and Knox signs that user in:

  a password (LDAP sign-in)  ->  SEMANTIC_SEARCH_URL         https://knox:8443/gateway/cdp-proxy-api/opensearch
  a Knox token               ->  SEMANTIC_SEARCH_TOKEN_URL   https://knox:8443/gateway/cdp-proxy-token/opensearch

The credential is passed on for the one request, to that address only, and is kept and logged nowhere.
"""
from __future__ import annotations

import re

import requests

from ..auth.context import current_credential
from ..errors import UpstreamError
from .rest import _error_text, read

INDEX_RE = re.compile(r"^(?![_.+-])[a-z0-9_.*-]{1,255}(,(?![_.+-])[a-z0-9_.*-]{1,255})*$")
VECTOR_TYPES = {"knn_vector", "sparse_vector", "rank_features", "semantic"}
LONGEST_LIST_OF_NUMBERS = 16   # a longer one in a document is an embedding: of no use to a reader, and very long
MOST_FIELDS = 300


def check_index(name: str) -> str:
    """An index name, a pattern with *, or several separated by commas. Not a path into the rest of the API."""
    if not INDEX_RE.match(name or ""):
        raise ValueError(f"invalid index name: {name!r}")
    return name


class SemanticSearch:
    def __init__(self, settings):
        self.settings = settings
        self.verify = settings.ca_bundle or True

    def base_url(self, credential: str) -> str:
        scheme = credential.partition(" ")[0].lower()
        base = {"basic": self.settings.semantic_search_url, "bearer": self.settings.semantic_search_token_url}.get(scheme, "")
        if not base:
            raise ValueError("Semantic Search is not set up for this kind of sign-in "
                             "(SEMANTIC_SEARCH_URL takes a password, SEMANTIC_SEARCH_TOKEN_URL a Knox token)")
        return base

    def request(self, method: str, path: str, params: dict | None = None, body=None):
        credential = current_credential.get()
        if not credential:
            raise ValueError("Semantic Search needs the caller's own sign-in: there is no credential to hand to Knox")
        response = requests.request(
            method, f"{self.base_url(credential)}/{path.lstrip('/')}", params=params, json=body,
            headers={"Accept": "application/json", "Authorization": credential, "X-Requested-By": "cloudera-mcp"},
            timeout=self.settings.http_timeout_seconds, verify=self.verify,
            allow_redirects=False)   # a credential is never carried to wherever a redirect points
        if 300 <= response.status_code < 400:
            raise UpstreamError(response.status_code, "Knox answered with a redirect: check the topology in the Semantic Search address")
        return read(response, _reason)


def _reason(response) -> str:
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        return _error_text(response)
    if isinstance(error, dict) and error.get("reason"):
        return str(error["reason"])[:300]
    return str(error)[:300] if error else _error_text(response)


def fields_of(mappings: dict) -> list[dict]:
    """The fields of an index mapping, nested ones by their dotted name."""
    out: list[dict] = []

    def walk(properties: dict, prefix: str) -> None:
        for name, spec in sorted((properties or {}).items()):
            if len(out) >= MOST_FIELDS or not isinstance(spec, dict):
                continue
            if "properties" in spec and "type" not in spec:
                walk(spec["properties"], f"{prefix}{name}.")
                continue
            field = {"name": prefix + name, "type": spec.get("type", "object")}
            if field["type"] in VECTOR_TYPES:
                field["vector"] = True
            for extra in ("dimension", "model_id"):
                if spec.get(extra) is not None:
                    field[extra] = spec[extra]
            out.append(field)
            if "properties" in spec:
                walk(spec["properties"], f"{prefix}{name}.")

    walk(mappings.get("properties") or {}, "")
    return out


def without_vectors(value):
    """A document as a reader needs it: an embedding is replaced by a note that it was there."""
    if isinstance(value, dict):
        return {key: without_vectors(item) for key, item in value.items()}
    if isinstance(value, list):
        if len(value) > LONGEST_LIST_OF_NUMBERS and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value):
            return f"<vector of {len(value)} numbers left out>"
        return [without_vectors(item) for item in value]
    return value


def hits_of(data: dict | None) -> dict:
    found = (data or {}).get("hits") or {}
    total = found.get("total")
    return {
        "total": total.get("value") if isinstance(total, dict) else total,
        "total_is_lower_bound": isinstance(total, dict) and total.get("relation") == "gte",
        "duration_ms": (data or {}).get("took"),
        "timed_out": bool((data or {}).get("timed_out")),
        "hits": [{"index": hit.get("_index"), "id": hit.get("_id"), "score": hit.get("_score"),
                  "source": without_vectors(hit.get("_source") or {})} for hit in found.get("hits") or []],
    }
