#!/usr/bin/env python3
"""A running cloudera-mcp server, checked as one user sees it: the sign-in, each service's tools, the bridge.

  python check_as_user.py URL                       asks for a user id and a password (LDAP sign-in)
  python check_as_user.py URL --knox-token          asks for a Knox token (pasted, not shown)
  python check_as_user.py URL --ticket-cache FILE   uses a Kerberos ticket that is already there (through the bridge)

URL is the server's MCP address, for example https://host:8770/mcp.

It only reads. It prints counts and names: no rows, no password, no token. A sign-in that the server refuses is not
tried again, since a directory locks an account after so many wrong passwords.

Run it with the Python that has cloudera-mcp installed, on a machine that reaches the server.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import getpass
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.client.streamable_http import streamable_http_client

from cloudera_mcp.settings import env_value

OK, DENIED, FAILED, SKIPPED = "ok", "거절", "실패", "생략"
SERVICES = ("impala", "ranger", "atlas", "semantic_search")
# what must not reach the screen even inside another service's error text: tokens and the ids a gateway gives them
SECRET_LIKE = re.compile(r"eyJ[A-Za-z0-9_.-]{10,}|[0-9a-f]{8}\.\.\.[0-9a-f]{4,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{20,}")
COUNTS = ("total", "hidden", "row_count", "count", "approximate_count")
# Harmless whatever happens to it: this server refuses it for what it is, and Impala would refuse it for the table.
WRITING_STATEMENT = "insert into zz_no_such_table_check_as_user values (1)"


class Lines:
    """What the check found, a line at a time."""

    def __init__(self):
        self.marks: list[str] = []

    def head(self, title: str) -> None:
        print(f"\n[{title}]", flush=True)

    def say(self, mark: str, what: str, fact: str = "") -> None:
        self.marks.append(mark)
        print(f"  {mark:4s} {what:30s} {fact}", flush=True)

    def summary(self) -> str:
        return " · ".join(f"{mark} {self.marks.count(mark)}" for mark in (OK, DENIED, FAILED, SKIPPED))


def innermost(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def short(text) -> str:
    """The part of a refusal or an error that says why, with anything secret-like taken out."""
    text = SECRET_LIKE.sub("<가림>", " ".join(str(text).split()))
    found = re.search(r"refused\[[^\]]+\].*|HTTP \d{3}.*", text)
    return (found.group(0) if found else text)[:120]


def sizes(data: dict) -> str:
    """How much came back: the length of each list and the counts, never a value."""
    parts = [f"{key} {len(value)}건" for key, value in data.items() if isinstance(value, list)]
    parts += [f"{key}={data[key]}" for key in COUNTS if isinstance(data.get(key), int)]
    return ", ".join(parts) or "받음"


# how a service says "not for this user". Impala's own words are passed on as they are, so they are looked for here
REFUSAL_WORDS = ("http 403", "not allowed", "권한", "unknown token", "authorizationexception", "does not have privileges",
                 "not authorized", "access denied")


def refused_by_the_service(why: str) -> bool:
    """A service, or the gateway before it, that answered "not for this user" or "not with this token": a matter of
    rights and of the gateway's settings, not a fault of this server. A service that does not let the server act for
    users at all is a fault of the set-up, and is not counted here."""
    said = why.lower()
    return "does not let this server act" not in said and any(word in said for word in REFUSAL_WORDS)


def with_a_hint(why: str) -> str:
    if "Unknown token" in why:
        return why + "  (Knox가 이 토큰을 이 서비스용으로 받지 않음: 토큰을 준 토폴로지와 받는 토폴로지의 설정)"
    return why


async def ask(client, name: str, arguments: dict | None = None) -> tuple[dict | None, str]:
    """A tool's result, or None and why there is none."""
    try:
        result = await client.call_tool(name, arguments or {})
    except Exception as exc:  # noqa: BLE001 - every failure becomes a line of the report
        return None, short(innermost(exc))
    text = result.content[0].text if result.content else ""
    if result.is_error:
        return None, short(text)
    try:
        return json.loads(text), ""
    except ValueError:
        return None, short(text)


class Header(httpx2.Auth):
    def __init__(self, value: str):
        self.value = value

    def auth_flow(self, request):
        request.headers["Authorization"] = self.value
        yield request


@asynccontextmanager
async def connected(url: str, header: str, verify, mode: str):
    async with httpx2.AsyncClient(auth=Header(header), verify=verify, timeout=httpx2.Timeout(30, read=300)) as http:
        async with Client(streamable_http_client(url, http_client=http), mode=mode) as client:
            yield client


def health(url: str, verify, lines: Lines) -> None:
    try:
        said = httpx2.get(url.rsplit("/", 1)[0] + "/healthz", verify=verify, timeout=10).json()
        ways = said.get("caller_auth")
        lines.say(OK, "서버 상태", f"버전 {said.get('version')}, 로그인 방식 {'+'.join(ways) if isinstance(ways, list) else ways}, 도구 {said.get('tools')}개")
    except Exception as exc:  # noqa: BLE001
        lines.say(FAILED, "서버 상태", short(exc))


def at_the_door(url: str, header: str, verify) -> tuple[int, str]:
    """One request with the credential, and no more: the status the server answered and who it took the caller for."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "whoami", "arguments": {}}}
    answer = httpx2.post(url, json=body, verify=verify, timeout=30,
                         headers={"Authorization": header, "Accept": "application/json, text/event-stream"})
    if answer.status_code != 200:
        return answer.status_code, ""
    try:
        return 200, json.loads(answer.json()["result"]["content"][0]["text"]).get("user", "")
    except (ValueError, KeyError, IndexError, TypeError):
        return 200, ""


async def services(client, names: set[str], lines: Lines, only: tuple[str, ...] = SERVICES) -> None:
    async def one(what: str, name: str, arguments: dict | None = None, fact=sizes) -> dict | None:
        if name not in names:
            lines.say(SKIPPED, what, "서버에 이 도구가 없음")
            return None
        data, why = await ask(client, name, arguments)
        if data is None:
            lines.say(DENIED if refused_by_the_service(why) else FAILED, what, with_a_hint(why))
            return None
        lines.say(OK, what, fact(data))
        return data

    def has(title: str, prefix: str) -> bool:
        if prefix.rstrip("_") not in only:
            return False
        lines.head(title)
        if not any(name.startswith(prefix) for name in names):
            lines.say(SKIPPED, title, "서버에 이 서비스가 없음")
            return False
        return True

    table = ""
    if has("Impala", "impala_"):
        await one("데이터베이스 목록", "impala_list_databases")
        tables = await one("테이블 목록", "impala_list_tables", fact=lambda d: f"{d.get('database')}: 테이블 {len(d.get('tables', []))}개")
        table = next(iter((tables or {}).get("tables") or []), "")
        if table:
            await one("테이블 구조", "impala_describe_table", {"table": table}, lambda d: f"{table}: {sizes(d)}")
            await one("조회 (건수 세기)", "impala_execute_query", {"query": f"select count(*) as n from {table}"},
                      lambda d: f"{d.get('row_count')}행, {d.get('duration_ms')}ms")
            await one("실행 계획", "impala_explain_query", {"query": f"select count(*) as n from {table}"})
            await one("테이블 상세", "impala_get_table_details", {"table": table})
        if "impala_execute_query" in names:
            data, why = await ask(client, "impala_execute_query", {"query": WRITING_STATEMENT})
            lines.say(OK if data is None and "query.read_only" in why else FAILED, "쓰기 문장을 거절하는가", why or "거절하지 않음")

    if has("Ranger", "ranger_"):
        await one("서비스 목록", "ranger_list_services")
        await one("정책 검색", "ranger_search_policies", {"limit": 1})
        await one("내 역할", "ranger_get_user_roles", fact=lambda d: f"{d.get('user')}: 역할 {len(d.get('roles', []))}개")
        await one("정책 변경 이력 (관리자용)", "ranger_search_changes", {"limit": 1})
        await one("접근 감사 (관리자용)", "ranger_search_access_audits", {"limit": 1})

    if has("Atlas", "atlas_"):
        await one("분류 목록", "atlas_list_classifications")
        await one("엔티티 검색", "atlas_search_entities", {"query": table, "limit": 1})
        await one("용어집 목록", "atlas_list_glossaries")

    if has("Semantic Search", "semantic_search_"):
        found = await one("인덱스 목록", "semantic_search_list_indices")
        index = next((entry.get("index", "") for entry in (found or {}).get("indices") or [] if isinstance(entry, dict)), "")
        if index:
            await one("인덱스 구조", "semantic_search_describe_index", {"index": index},
                      lambda d: f"{index}: 필드 {sum(len(entry.get('fields') or []) for entry in d.get('indices') or [])}개")
            await one("문서 수", "semantic_search_count_documents", {"index": index})
            # OpenSearch stops counting at 10,000 unless asked to go on: the total is then "at least"
            await one("문서 검색 (1건)", "semantic_search_query_documents", {"index": index, "query": {"match_all": {}}, "limit": 1},
                      lambda d: sizes(d) + (" 이상 (OpenSearch가 여기까지만 셈)" if d.get("total_is_lower_bound") else ""))


async def as_caller(url: str, header: str, verify, lines: Lines, only: tuple[str, ...] = SERVICES) -> str:
    """Everything a client with this credential can do. The user the server took it for, or "" when it refused."""
    lines.head("로그인")
    try:
        status, user = at_the_door(url, header, verify)
    except Exception as exc:  # noqa: BLE001
        lines.say(FAILED, "로그인", "서버에 닿지 못함: " + short(exc))
        return ""
    if status != 200:
        lines.say(FAILED, "로그인", {401: "서버가 거절함 (HTTP 401). 아이디·비밀번호나 토큰을 확인하세요. 다시 시도하지 않습니다",
                                   403: "허용되지 않은 사용자 (HTTP 403)",
                                   429: "로그인 실패가 많아 잠시 막혀 있음 (HTTP 429)"}.get(status, f"HTTP {status}"))
        return ""
    lines.say(OK, "로그인", f"{user} (으)로 들어감")

    lines.head("MCP 규격")
    listed: dict[str, set[str]] = {}
    for mode, what in (("auto", "새 규격으로 연결"), ("legacy", "이전 규격으로 연결")):
        try:
            async with connected(url, header, verify, mode) as client:
                listed[mode] = {tool.name for tool in (await client.list_tools()).tools}
                data, why = await ask(client, "whoami")
                same = bool(data) and data.get("user") == user
                lines.say(OK if same else FAILED, what,
                          f"규격 {client.protocol_version}, 도구 {len(listed[mode])}개, 사용자 {data.get('user') if data else why}")
        except Exception as exc:  # noqa: BLE001
            lines.say(FAILED, what, short(innermost(exc)))
    if len(listed) == 2:
        lines.say(OK if listed["auto"] == listed["legacy"] else FAILED, "두 규격의 도구 목록이 같은가",
                  "같음" if listed["auto"] == listed["legacy"] else "다름")
    if listed:
        mode = "auto" if "auto" in listed else "legacy"
        async with connected(url, header, verify, mode) as client:
            await services(client, listed[mode], lines, only)
    return user


async def through_the_bridge(what: str, url: str, credential: dict, ca_bundle: str, lines: Lines, expected: str = "",
                             more: tuple[str, ...] = ()) -> str:
    """The stdio bridge as an MCP client would start it. The user the remote server took it for."""
    command = shutil.which("cloudera-mcp-bridge", path=str(Path(sys.executable).parent)) or shutil.which("cloudera-mcp-bridge")
    if not command:
        lines.say(SKIPPED, what, "cloudera-mcp-bridge 명령이 없음")
        return ""
    env = {key: os.environ[key] for key in ("PATH", "LANG", "KRB5_CONFIG", "PYTHONPATH") if key in os.environ}
    env.update(credential, CLOUDERA_MCP_URL=url)
    if ca_bundle:
        env["CLOUDERA_MCP_CA_BUNDLE"] = ca_bundle
    try:
        async with Client(StdioServerParameters(command=command, env=env)) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            data, why = await ask(client, "whoami")
            user = (data or {}).get("user", "")
            right = bool(user) and (not expected or user == expected)
            lines.say(OK if right else FAILED, what, f"도구 {len(names)}개, 사용자 {user}" if data else why)
            for name in more:
                if name in names:
                    data, why = await ask(client, name)
                    lines.say(OK if data is not None else DENIED if refused_by_the_service(why) else FAILED, f"  {name}",
                              sizes(data) if data is not None else with_a_hint(why))
            return user
    except Exception as exc:  # noqa: BLE001
        lines.say(FAILED, what, short(innermost(exc)))
        return ""


def ticket_for(user: str, password: str) -> tuple[str, str]:
    """A Kerberos ticket for the user in a file of its own that only this account reads. ("", why) when there is none."""
    if not shutil.which("kinit"):
        return "", "kinit 명령이 없음"
    handle, path = tempfile.mkstemp(prefix="krb5cc_check_as_user_")
    os.close(handle)
    try:
        done = subprocess.run(["kinit", "-c", f"FILE:{path}", user], input=password + "\n", text=True, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        os.unlink(path)
        return "", short(exc)
    if done.returncode:
        os.unlink(path)
        return "", short((done.stderr.strip().splitlines() or ["kinit 실패"])[-1])
    return path, ""


def from_settings_file(path: str) -> dict:
    """Where the Knox token address and the CA bundle are, read from the server's settings file when it can be read."""
    found = {}
    if path and os.access(path, os.R_OK):
        for raw in Path(path).read_text().splitlines():
            key, sep, value = raw.strip().partition("=")
            if sep and key.strip() in ("KNOX_TOKEN_URL", "CA_BUNDLE"):
                found[key.strip()] = env_value(value)
    return found


NOTHING_SENT = 2   # the exit code when there was nothing to sign in with


def asked(prompt: str) -> str:
    """What the person types at a prompt. An empty line is asked again, twice: a command pasted with the line break
    after it would otherwise be taken as an empty answer."""
    for _ in range(3):
        try:
            typed = input(prompt).strip()
        except EOFError:
            return ""
        if typed:
            return typed
    return ""


async def check(args) -> int:
    lines = Lines()
    settings = from_settings_file(args.env_file)
    ca_bundle = args.ca_bundle or settings.get("CA_BUNDLE", "")
    token_url = args.knox_token_url or settings.get("KNOX_TOKEN_URL", "")
    verify = ssl.create_default_context(cafile=ca_bundle) if ca_bundle and args.url.startswith("https") else True
    only = tuple(part.strip() for part in args.only.split(",") if part.strip()) or SERVICES
    after_a_token = tuple(name for name in ("impala_list_tables", "semantic_search_list_indices") if name.startswith(only))

    lines.head("서버")
    health(args.url, verify, lines)

    if args.ticket_cache:
        lines.head("Kerberos 티켓 → Knox 토큰 → 브리지")
        if not token_url:
            lines.say(SKIPPED, "브리지 (Kerberos 방식)", "Knox 토큰 주소를 모름: --knox-token-url 또는 --env-file")
        else:
            await through_the_bridge("브리지 (Kerberos 방식)", args.url, {"KNOX_TOKEN_URL": token_url, "KRB5CCNAME": f"FILE:{args.ticket_cache}"},
                                     ca_bundle, lines, more=after_a_token)
    elif args.knox_token:
        token = getpass.getpass("Knox 토큰 (붙여 넣으세요. 화면에 보이지 않습니다): ").strip()
        if not token:
            print("토큰이 비어 있습니다. 서버에 아무것도 보내지 않았습니다.")
            return NOTHING_SENT
        user = await as_caller(args.url, "Bearer " + token, verify, lines, only)
        if user:
            lines.head("브리지")
            await through_the_bridge("브리지 (토큰 방식)", args.url, {"CLOUDERA_MCP_TOKEN": token}, ca_bundle, lines, user)
    else:
        name = asked("아이디: ")
        password = getpass.getpass("비밀번호 (화면에 보이지 않습니다): ") if name else ""
        if not name or not password:
            print(f"{'비밀번호' if name else '아이디'}가 비어 있습니다. 서버에 아무것도 보내지 않았습니다.")
            return NOTHING_SENT
        header = "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()
        user = await as_caller(args.url, header, verify, lines, only)
        if user:
            lines.head("브리지")
            await through_the_bridge("브리지 (아이디·비밀번호 방식)", args.url, {"CLOUDERA_MCP_USER": name, "CLOUDERA_MCP_PASSWORD": password},
                                     ca_bundle, lines, user)
            lines.head("Kerberos 티켓 → Knox 토큰 → 브리지")
            if args.no_kerberos:
                lines.say(SKIPPED, "브리지 (Kerberos 방식)", "--no-kerberos")
            elif not token_url:
                lines.say(SKIPPED, "브리지 (Kerberos 방식)", "Knox 토큰 주소를 모름: --knox-token-url 또는 --env-file")
            else:
                # only after the server took this password: a wrong one is never sent to the KDC
                cache, why = ticket_for(name, password)
                if not cache:
                    lines.say(SKIPPED, "브리지 (Kerberos 방식)", "티켓을 받지 못함: " + why)
                else:
                    try:
                        await through_the_bridge("브리지 (Kerberos 방식)", args.url, {"KNOX_TOKEN_URL": token_url, "KRB5CCNAME": f"FILE:{cache}"},
                                                 ca_bundle, lines, user, more=after_a_token)
                    finally:
                        os.unlink(cache)

    print(f"\n결과: {lines.summary()}")
    print("  거절 = 그 서비스나 Knox가 이 계정·토큰에 허용하지 않은 것(권한, 설정). 실패 = 확인이 필요한 것.")
    return 1 if FAILED in lines.marks else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="실행 중인 cloudera-mcp 서버를 사용자 한 명의 계정으로 확인합니다. 읽기만 합니다.")
    parser.add_argument("url", help="서버의 MCP 주소. 예: https://host:8770/mcp")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--knox-token", action="store_true", help="아이디·비밀번호 대신 Knox 토큰을 물어봅니다")
    how.add_argument("--ticket-cache", metavar="FILE", help="이미 받은 Kerberos 티켓 파일로 확인합니다 (비밀번호를 묻지 않음)")
    parser.add_argument("--no-kerberos", action="store_true", help="비밀번호로 티켓을 받아 Knox 토큰 방식까지 확인하는 단계를 건너뜁니다")
    parser.add_argument("--only", default="", metavar="SERVICES", help="이 서비스의 도구만 확인합니다. 쉼표로 구분: " + ",".join(SERVICES))
    parser.add_argument("--env-file", default="", metavar="FILE", help="서버 설정 파일. KNOX_TOKEN_URL과 CA_BUNDLE을 여기서 읽습니다")
    parser.add_argument("--knox-token-url", default="", help="Kerberos 티켓으로 Knox 토큰을 받는 주소")
    parser.add_argument("--ca-bundle", default="", metavar="FILE", help="믿을 인증서 묶음(PEM)")
    args = parser.parse_args()
    unknown = [part.strip() for part in args.only.split(",") if part.strip() and part.strip() not in SERVICES]
    if unknown:
        parser.error(f"--only: {', '.join(unknown)} 은(는) 없는 서비스입니다. 쓸 수 있는 이름: {', '.join(SERVICES)}")
    return asyncio.run(check(args))


if __name__ == "__main__":
    sys.exit(main())
