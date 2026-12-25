"""Semantic Search through Knox: the caller's own credential goes to Knox, and nowhere else."""
import pytest
from starlette.testclient import TestClient

from cloudera_mcp.clients import semantic_search
from cloudera_mcp import server as server_module
from cloudera_mcp.settings import Settings
from cloudera_mcp.auth.context import current_credential
from cloudera_mcp.errors import AuthError, UpstreamError
from cloudera_mcp.clients.semantic_search import SemanticSearch, check_index, fields_of, hits_of, without_vectors

from conftest import basic
from test_server import FakeImpala, call, rpc

PASSWORD_URL = "https://knox.example:8443/gateway/cdp-proxy-api/opensearch"
TOKEN_URL = "https://knox.example:8443/gateway/cdp-proxy-token/opensearch"


class Answer:
    def __init__(self, status=200, data=None, text=""):
        self.status_code, self._data, self.text = status, data, text
        self.content = b"x" if (data is not None or text) else b""

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


@pytest.fixture
def sent(monkeypatch):
    """What the client sent to Knox, and the answer it gets back."""
    box = {"calls": [], "answer": Answer(200, {"ok": True})}

    def request(method, url, **more):
        box["calls"].append(dict(more, method=method, url=url))
        return box["answer"]

    monkeypatch.setattr(semantic_search.requests, "request", request)
    return box


def settings(monkeypatch, **env) -> Settings:
    for key, value in dict({"CALLER_AUTH": "ldap", "LDAP_URL": "ldaps://ipa:636", "LDAP_USER_DN_PATTERN": "uid={user},cn=users,dc=x",
                            "BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw"}, **env).items():
        monkeypatch.setenv(key, value)
    return Settings()


def as_caller(credential):
    return current_credential.set(credential)


# ── the client ──────────────────────────────────────────────────────────────────────────────
def test_a_password_goes_to_the_password_address_and_a_token_to_the_token_address(monkeypatch, sent):
    client = SemanticSearch(settings(monkeypatch, SEMANTIC_SEARCH_URL=PASSWORD_URL, SEMANTIC_SEARCH_TOKEN_URL=TOKEN_URL))
    for credential, base in ((basic("advisor", "right"), PASSWORD_URL), ("Bearer abc.def.ghi", TOKEN_URL)):
        token = as_caller(credential)
        try:
            assert client.request("POST", "docs/_search", None, {"query": {"match_all": {}}}) == {"ok": True}
        finally:
            current_credential.reset(token)
        made = sent["calls"][-1]
        assert made["url"] == base + "/docs/_search" and made["method"] == "POST"
        assert made["headers"]["Authorization"] == credential          # the caller's own, as presented
        assert made["allow_redirects"] is False and made["json"] == {"query": {"match_all": {}}}


def test_nothing_is_sent_without_a_credential_or_to_an_address_that_is_not_set(monkeypatch, sent):
    client = SemanticSearch(settings(monkeypatch, SEMANTIC_SEARCH_URL=PASSWORD_URL))
    with pytest.raises(ValueError, match="no credential"):
        client.request("GET", "_cat/indices")
    token = as_caller("Bearer abc.def.ghi")                              # a token, but only the password address is set
    try:
        with pytest.raises(ValueError, match="not set up for this kind of sign-in"):
            client.request("GET", "_cat/indices")
    finally:
        current_credential.reset(token)
    assert sent["calls"] == []


def test_a_redirect_is_not_followed_and_a_refusal_gives_the_reason(monkeypatch, sent):
    client = SemanticSearch(settings(monkeypatch, SEMANTIC_SEARCH_URL=PASSWORD_URL))
    token = as_caller(basic("advisor", "right"))
    try:
        sent["answer"] = Answer(302, None, "moved")
        with pytest.raises(UpstreamError) as error:
            client.request("GET", "_cat/indices")
        assert error.value.status == 302 and "redirect" in str(error.value)
        sent["answer"] = Answer(403, {"error": {"type": "security_exception", "reason": "no permissions for [indices:data/read/search]"}, "status": 403})
        with pytest.raises(UpstreamError) as error:
            client.request("POST", "docs/_search", None, {})
        assert error.value.status == 403 and "no permissions for [indices:data/read/search]" in str(error.value)
        sent["answer"] = Answer(401, None, "<html><title>Error 401 Unauthorized</title></html>")
        with pytest.raises(UpstreamError) as error:
            client.request("GET", "_cat/indices")
        assert "Error 401 Unauthorized" in str(error.value)
    finally:
        current_credential.reset(token)


# ── what is taken out of an answer ──────────────────────────────────────────────────────────
def test_an_index_name_cannot_reach_the_rest_of_the_api():
    for good in ("docs", "docs-2026.12", "docs-*", "*", "docs,faq_ko"):
        assert check_index(good) == good
    for bad in ("", "_plugins/_security/api/roles", "_all", ".opendistro_security", "docs/_delete_by_query", "Docs", "docs?x=1", "a,,b", "-docs"):
        with pytest.raises(ValueError):
            check_index(bad)


def test_fields_are_listed_by_dotted_name_and_vector_fields_are_marked():
    mapping = {"properties": {"title": {"type": "text"}, "embedding": {"type": "knn_vector", "dimension": 768},
                              "body": {"type": "semantic", "model_id": "m-1"},
                              "meta": {"properties": {"author": {"type": "keyword"}, "pages": {"type": "integer"}}}}}
    assert fields_of(mapping) == [
        {"name": "body", "type": "semantic", "vector": True, "model_id": "m-1"},
        {"name": "embedding", "type": "knn_vector", "vector": True, "dimension": 768},
        {"name": "meta.author", "type": "keyword"}, {"name": "meta.pages", "type": "integer"},
        {"name": "title", "type": "text"}]
    assert fields_of({}) == []


def test_embeddings_are_left_out_of_what_comes_back():
    vector = [0.1] * 768
    source = {"title": "휴가 규정", "embedding": vector, "tags": ["인사", "규정"], "pages": [1, 2, 3], "part": {"embedding": vector, "text": "본문"}}
    out = without_vectors(source)
    assert out == {"title": "휴가 규정", "embedding": "<vector of 768 numbers left out>", "tags": ["인사", "규정"], "pages": [1, 2, 3],
                   "part": {"embedding": "<vector of 768 numbers left out>", "text": "본문"}}
    assert source["embedding"] is vector                                 # the answer itself is not changed
    found = hits_of({"took": 7, "timed_out": False, "hits": {"total": {"value": 10000, "relation": "gte"}, "hits": [
        {"_index": "docs", "_id": "a1", "_score": 1.5, "_source": source}]}})
    assert found["total"] == 10000 and found["total_is_lower_bound"] and found["duration_ms"] == 7
    assert found["hits"] == [{"index": "docs", "id": "a1", "score": 1.5, "source": out}]
    assert hits_of(None)["hits"] == [] and hits_of({"hits": {"total": 3, "hits": []}})["total"] == 3


# ── through the server ──────────────────────────────────────────────────────────────────────
class FakeSearch:
    refuse_counting = False
    names = (".opendistro_security", "faq", "docs")
    more_mappings: dict = {}

    def __init__(self):
        self.calls = []

    def request(self, method, path, params=None, body=None):
        self.calls.append({"method": method, "path": path, "params": params, "body": body, "credential": current_credential.get()})
        if path.startswith("_resolve/index/"):
            return {"indices": [{"name": index_name} for index_name in self.names], "aliases": [], "data_streams": []}
        if path.endswith("/_stats/docs"):
            if self.refuse_counting:
                raise UpstreamError(403, "no permissions for [indices:monitor/stats]")
            return {"indices": {"docs": {"primaries": {"docs": {"count": 120}}}, ".opendistro_security": {"primaries": {"docs": {"count": 9}}}}}
        if path.endswith("/_mapping"):
            return {".kibana_1": {"mappings": {"properties": {"type": {"type": "keyword"}}}}, **self.more_mappings,
                    "docs": {"mappings": {"properties": {"content": {"type": "text"}, "embedding": {"type": "knn_vector", "dimension": 4}}}}}
        if path.endswith("/_count"):
            return {"count": 120}
        return {"took": 3, "hits": {"total": {"value": 1, "relation": "eq"}, "hits": [
            {"_index": "docs", "_id": "a1", "_score": 0.9, "_source": {"content": "연차 휴가는 15일입니다.", "embedding": [0.5] * 20}}]}}


def serve(monkeypatch, **env):
    made = settings(monkeypatch, IMPALA_HOSTS="impala.example", **env)
    assert made.check() == []
    impala, search = FakeImpala(), FakeSearch()
    seen = []
    run = impala.run
    impala.run = lambda user, sql, limit: (seen.append(current_credential.get()), run(user, sql, limit))[1]
    monkeypatch.setattr(server_module, "Impala", lambda settings, kerberos: impala)
    monkeypatch.setattr(server_module, "SemanticSearch", lambda settings: search)
    asgi, tools, _, authenticator, *_ = server_module.build(made)

    def bind(user, password):
        if password != "right":
            raise AuthError("bad")
    authenticator.ldap._bind = bind
    client = TestClient(asgi)
    client.search, client.tools, client.seen_by_impala = search, tools, seen
    return client


def test_the_tools_search_as_the_caller_with_the_callers_own_credential(monkeypatch):
    with serve(monkeypatch, SEMANTIC_SEARCH_URL=PASSWORD_URL) as client:
        auth = basic("advisor", "right")
        assert {"semantic_search_list_indices", "semantic_search_describe_index", "semantic_search_query_documents", "semantic_search_count_documents"} <= set(client.tools)
        _, who = call(client, "whoami", {}, auth)
        assert "semantic_search" in who["services"]

        _, listed = call(client, "semantic_search_list_indices", {}, auth)
        assert listed == {"indices": [{"index": "docs", "documents": 120}, {"index": "faq", "documents": None}], "total": 2, "truncated": False}
        assert [made["path"] for made in client.search.calls] == ["_resolve/index/*", "*/_stats/docs"]            # the cluster's own indices are left out
        client.search.refuse_counting = True
        _, listed = call(client, "semantic_search_list_indices", {"pattern": "d*", "limit": 1}, auth)
        assert listed == {"indices": [{"index": "docs", "documents": None}], "total": 2, "truncated": True}       # names without counts
        _, described = call(client, "semantic_search_describe_index", {"index": "docs"}, auth)
        assert [found["index"] for found in described["indices"]] == ["docs"]
        assert {"name": "embedding", "type": "knn_vector", "vector": True, "dimension": 4} in described["indices"][0]["fields"]

        _, found = call(client, "semantic_search_query_documents", {"index": "docs", "query": {"match": {"content": "연차"}}, "limit": 9999, "fields": ["content"]}, auth)
        assert found["hits"][0]["source"] == {"content": "연차 휴가는 15일입니다.", "embedding": "<vector of 20 numbers left out>"}
        made = client.search.calls[-1]
        assert made["method"] == "POST" and made["path"] == "docs/_search" and made["credential"] == auth
        assert made["body"] == {"query": {"match": {"content": "연차"}}, "size": 50, "timeout": "30s", "_source": ["content"]}   # capped at SEMANTIC_SEARCH_MAX_HITS

        _, counted = call(client, "semantic_search_count_documents", {"index": "docs"}, auth)
        assert counted == {"index": "docs", "count": 120} and client.search.calls[-1]["body"] == {"query": {"match_all": {}}}
        assert all(made["params"] is None for made in client.search.calls)   # nothing rides in the query string

        before = len(client.search.calls)
        for arguments in ({"index": "_plugins/_security/api/roles", "query": {"match_all": {}}}, {"index": "docs", "query": {}}):
            result, _ = call(client, "semantic_search_query_documents", arguments, auth)
            assert result["isError"]
        assert len(client.search.calls) == before                         # refused before anything was sent

        assert rpc(client, "tools/call", {"name": "semantic_search_count_documents", "arguments": {"index": "docs"}}, basic("advisor", "wrong")).status_code == 401


AUDIT_LOG_MAPPING = {"mappings": {"properties": {"audit_request_effective_user": {"type": "keyword"}}}}


def test_the_clusters_own_audit_log_is_left_out_of_what_a_wildcard_finds(monkeypatch):
    """Names as a real cluster gave them: 85 of 90 indices were the security audit log, one a day."""
    names = ("chunks--48686e22", "security-auditlog-2026.12.23", "security-auditlog-2026.12.24", "semantic-demo")
    with serve(monkeypatch, SEMANTIC_SEARCH_URL=PASSWORD_URL) as client:
        auth = basic("advisor", "right")
        client.search.names = names
        client.search.more_mappings = {"security-auditlog-2026.12.24": AUDIT_LOG_MAPPING}
        _, listed = call(client, "semantic_search_list_indices", {}, auth)
        assert [found["index"] for found in listed["indices"]] == ["chunks--48686e22", "semantic-demo"]
        assert (listed["total"], listed["truncated"], listed["hidden"]) == (2, False, 2)
        _, listed = call(client, "semantic_search_list_indices", {"limit": 1}, auth)
        assert (listed["total"], listed["truncated"], listed["hidden"]) == (2, True, 2)          # the limit counts what is shown

        _, described = call(client, "semantic_search_describe_index", {"index": "*"}, auth)
        assert [found["index"] for found in described["indices"]] == ["docs"]
        # asked for by its own name it is there: this tidies lists, Ranger decides who may read
        client.search.names = ("security-auditlog-2026.12.24",)
        _, listed = call(client, "semantic_search_list_indices", {"pattern": "security-auditlog-2026.12.24"}, auth)
        assert [found["index"] for found in listed["indices"]] == ["security-auditlog-2026.12.24"] and "hidden" not in listed
        _, described = call(client, "semantic_search_describe_index", {"index": "security-auditlog-2026.12.24"}, auth)
        assert "security-auditlog-2026.12.24" in [found["index"] for found in described["indices"]]
        _, listed = call(client, "semantic_search_list_indices", {"pattern": "security-*"}, auth)
        assert listed == {"indices": [], "total": 0, "truncated": False, "hidden": 1}


def test_a_site_names_its_own_indices_to_leave_out_or_none(monkeypatch):
    names = ("docs", "logs-app-1", "security-auditlog-2026.12.24", "tmp_load")
    with serve(monkeypatch, SEMANTIC_SEARCH_URL=PASSWORD_URL, SEMANTIC_SEARCH_HIDDEN_INDICES="logs-*, tmp_*") as client:
        client.search.names = names
        _, listed = call(client, "semantic_search_list_indices", {}, basic("advisor", "right"))
        assert [found["index"] for found in listed["indices"]] == ["docs", "security-auditlog-2026.12.24"] and listed["hidden"] == 2
    with serve(monkeypatch, SEMANTIC_SEARCH_URL=PASSWORD_URL, SEMANTIC_SEARCH_HIDDEN_INDICES="") as client:
        client.search.names = names
        _, listed = call(client, "semantic_search_list_indices", {}, basic("advisor", "right"))
        assert listed["total"] == 4 and "hidden" not in listed


def test_the_credential_is_not_kept_when_no_service_needs_it(monkeypatch):
    with serve(monkeypatch) as client:
        assert not any(name.startswith("semantic_search") for name in client.tools)
        call(client, "impala_execute_query", {"query": "select 1"}, basic("advisor", "right"))
        assert client.seen_by_impala == [""]
    with serve(monkeypatch, SEMANTIC_SEARCH_URL=PASSWORD_URL) as client:
        call(client, "impala_execute_query", {"query": "select 1"}, basic("advisor", "right"))
        assert client.seen_by_impala == [basic("advisor", "right")]       # held for the request, as the search tools need it


# ── settings ────────────────────────────────────────────────────────────────────────────────
def test_the_address_must_be_https_and_match_a_way_of_signing_in(monkeypatch):
    made = settings(monkeypatch, SEMANTIC_SEARCH_URL="http://knox.example:8443/gateway/cdp-proxy-api/opensearch")
    assert any("SEMANTIC_SEARCH_URL must be an https address" in problem for problem in made.check())
    made = settings(monkeypatch, SEMANTIC_SEARCH_URL="", SEMANTIC_SEARCH_TOKEN_URL=TOKEN_URL)      # callers sign in with a password
    assert any("hands the caller's own sign-in to Knox" in problem for problem in made.check())
    made = settings(monkeypatch, SEMANTIC_SEARCH_URL=PASSWORD_URL, SEMANTIC_SEARCH_TOKEN_URL="")
    assert made.check() == [] and made.semantic_search                    # and it may be the only service
    made = settings(monkeypatch, CALLER_AUTH="none", DEV_USER="dev", SEMANTIC_SEARCH_URL=PASSWORD_URL)
    assert any("hands the caller's own sign-in to Knox" in problem for problem in made.check())
