"""The REST client for Ranger and Atlas: the user it names, the connection it keeps, and when it asks again."""
import json
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from cloudera_mcp.clients import rest
from cloudera_mcp.settings import Settings
from cloudera_mcp.clients.rest import ClusterHttp
from cloudera_mcp.errors import UpstreamError


class Answer:
    def __init__(self, status=200, data=None, text=""):
        self.status_code, self._data, self.text = status, data, text
        self.content = b"x" if (data is not None or text) else b""

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


class Session:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def request(self, method, url, **more):
        self.calls.append(dict(more, method=method, url=url))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def client(monkeypatch):
    for key, value in {"BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw", "HTTP_TIMEOUT_SECONDS": "7"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(rest.time, "sleep", lambda seconds: None)
    made = ClusterHttp(Settings())

    def answers(*given):
        made._local.session = Session(*given)
        return made._local.session
    made.answers = answers
    return made


def test_the_call_names_the_user_and_leaves_out_empty_filters(client):
    session = client.answers(Answer(200, {"ok": True}))
    assert client.request("GET", "https://ranger:6182", "/service/plugins/policies", "advisor",
                          {"user": "", "group": None, "policyType": 0, "pageSize": 5}) == {"ok": True}
    (call,) = session.calls
    assert call["url"] == "https://ranger:6182/service/plugins/policies" and call["allow_redirects"] is False and call["timeout"] == 7
    assert call["params"] == {"policyType": 0, "pageSize": 5, "doAs": "advisor"}
    assert call["headers"]["Authorization"].startswith("Basic ") and call["headers"]["X-Requested-By"] == "cloudera-mcp"


def test_one_connection_is_kept_per_thread(client):
    import threading
    client._local.__dict__.clear()
    first = client._session()
    assert client._session() is first and isinstance(first, requests.Session)
    other = []
    worker = threading.Thread(target=lambda: other.append(client._session()))
    worker.start()
    worker.join()
    assert other[0] is not first


def test_a_closed_connection_or_a_gateway_error_is_asked_once_more(client):
    session = client.answers(requests.ConnectionError("Connection aborted"), Answer(200, [1]))
    assert client.request("GET", "https://atlas:31443", "api/atlas/v2/glossary", "advisor") == [1] and len(session.calls) == 2
    session = client.answers(Answer(503, None, "starting"), Answer(200, [2]))
    assert client.request("POST", "https://atlas:31443", "api/atlas/v2/search/basic", "advisor", None, {"query": "x"}) == [2]
    assert len(session.calls) == 2                                      # a search is a read: it can be sent again too

    session = client.answers(requests.ConnectionError("refused"), requests.ConnectionError("refused"))
    with pytest.raises(UpstreamError) as error:
        client.request("GET", "https://atlas:31443", "api/atlas/v2/glossary", "advisor")
    assert str(error.value) == "could not reach atlas:31443: refused" and error.value.status == 0 and len(session.calls) == 2
    wrapped = type("MaxRetryError", (Exception,), {"reason": "HTTPSConnection(host='atlas', port=31443): Failed to establish a new connection: [Errno 111] Connection refused"})()
    assert rest.cause(requests.ConnectionError(wrapped)) == "Failed to establish a new connection: [Errno 111] Connection refused"
    session = client.answers(Answer(503, None, "<html><title>Service Unavailable</title></html>"), Answer(503, None, "<html><title>Service Unavailable</title></html>"))
    with pytest.raises(UpstreamError) as error:
        client.request("GET", "https://atlas:31443", "api/atlas/v2/glossary", "advisor")
    assert error.value.status == 503 and "Service Unavailable" in str(error.value) and len(session.calls) == 2


def test_a_refusal_and_a_timeout_are_not_asked_again(client):
    session = client.answers(Answer(403, {"statusCode": 403, "msgDesc": "User is not allowed to access the API"}))
    with pytest.raises(UpstreamError) as error:
        client.request("GET", "https://ranger:6182", "service/assets/accessAudit", "advisor")
    assert error.value.status == 403 and str(error.value) == "HTTP 403: User is not allowed to access the API" and len(session.calls) == 1
    session = client.answers(requests.Timeout("read timed out"))
    with pytest.raises(UpstreamError, match="ranger:6182 did not answer within 7 seconds"):
        client.request("GET", "https://ranger:6182", "service/assets/accessAudit", "advisor")
    assert len(session.calls) == 1
    session = client.answers(Answer(200, None, "<html>login</html>"))
    with pytest.raises(UpstreamError, match="non-JSON response"):
        client.request("GET", "https://ranger:6182", "service/x", "advisor")
    assert client.answers(Answer(204)) and client.request("GET", "https://ranger:6182", "service/x", "advisor") is None


def test_a_service_address_may_be_written_with_or_without_the_path_this_server_adds(monkeypatch):
    monkeypatch.setenv("RANGER_URL", "https://ranger:6182/service/")
    monkeypatch.setenv("ATLAS_URL", "https://atlas:31443/api/atlas/v2")
    settings = Settings()
    assert settings.ranger_url == "https://ranger:6182" and settings.atlas_url == "https://atlas:31443"
    monkeypatch.setenv("ATLAS_URL", "https://atlas:31443/")
    assert Settings().atlas_url == "https://atlas:31443"


class SessionCookieService(BaseHTTPRequestHandler):
    """Answers as Ranger Admin and Atlas do. A request with no session cookie starts a session for the user it names
    (doAs) and is handed the cookie. A request that carries the cookie runs as that session's user, whoever it names."""
    protocol_version = "HTTP/1.1"   # the connection stays open between requests, as it does to the real services

    def do_GET(self):
        named = parse_qs(urlsplit(self.path).query).get("doAs", [""])[0]
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        user = cookie["SESSION"].value if "SESSION" in cookie else named
        body = json.dumps({"user": user, "sent_cookie": "SESSION" in cookie}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if "SESSION" not in cookie:
            self.send_header("Set-Cookie", f"SESSION={named}; Path=/; HttpOnly")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_one_users_session_at_the_service_is_never_carried_to_the_next_user(monkeypatch):
    """Found on a real cluster: the kept connection also kept the services' session cookie, and Ranger and Atlas then
    ran every later request as the first user of that connection, whatever user the request named."""
    for key, value in {"BACKEND_AUTH": "basic", "BACKEND_USER": "svc", "BACKEND_PASSWORD": "pw", "IMPERSONATE": "true"}.items():
        monkeypatch.setenv(key, value)
    service = ThreadingHTTPServer(("127.0.0.1", 0), SessionCookieService)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    http = ClusterHttp(Settings())
    try:
        base = f"http://127.0.0.1:{service.server_address[1]}"
        asked = ["admin", "analyst", "admin", "planner"]
        seen = [http.request("GET", base, "who", user) for user in asked]
    finally:
        service.shutdown()
        service.server_close()
    assert [answer["user"] for answer in seen] == asked      # each request ran as the user it named
    assert not any(answer["sent_cookie"] for answer in seen)  # and none carried a session of an earlier one
    assert len(http._session().cookies) == 0                  # nothing is kept to carry
