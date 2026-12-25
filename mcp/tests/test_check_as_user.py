"""The check a person runs with their own credential (examples/check_as_user.py), against this server on a socket of
this machine with stand-ins for the cluster."""
import importlib.util
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "examples" / "check_as_user.py"


def checked(url, typed, *more):
    # a session of its own has no terminal, so what the script asks for is read from `typed`
    return subprocess.run([sys.executable, str(SCRIPT), url, *more], input=typed, text=True, capture_output=True,
                          timeout=120, start_new_session=True)


def test_it_reports_what_the_person_can_do_and_never_shows_the_token(knox_server, mint):
    token = mint(sub="analyst")
    done = checked(knox_server.url, token + "\n", "--knox-token")
    said = done.stdout
    assert "analyst (으)로 들어감" in said
    assert "규격 2026-07-28" in said and "규격 2025-11-25" in said and "두 규격의 도구 목록이 같은가" in said
    assert "refused[query.read_only]" in said                 # the statement that writes was refused by this server
    assert [call for call in knox_server.impala.calls if "insert" in str(call).lower()] == []   # and never reached Impala
    assert token not in said and token not in done.stderr
    assert "결과: ok " in said


def test_a_credential_the_server_refuses_is_sent_once(knox_server):
    done = checked(knox_server.url, "not-a-token\n", "--knox-token")
    assert done.returncode == 1 and "다시 시도하지 않습니다" in done.stdout
    assert len(knox_server.got) == 1    # a wrong password sent again would count again against the account


def test_only_the_services_asked_for_are_checked(knox_server, mint):
    done = checked(knox_server.url, mint(sub="analyst") + "\n", "--knox-token", "--only", "ranger")
    assert "[Ranger]" in done.stdout and "[Impala]" not in done.stdout and "[Atlas]" not in done.stdout
    assert knox_server.impala.calls == []

    sent = len(knox_server.got)
    wrong = checked(knox_server.url, "", "--only", "ranger,hive")
    assert wrong.returncode == 2 and "hive" in wrong.stderr
    assert len(knox_server.got) == sent    # a name that is no service is said before anything is asked or sent


def test_a_missing_right_is_told_apart_from_a_fault():
    spec = importlib.util.spec_from_file_location("check_as_user", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    refused = script.refused_by_the_service
    assert refused("HTTP 403: User is not allowed to access the API")
    assert refused("AuthorizationException: User 'analyst' does not have privileges to execute 'SELECT' on: sales.orders")
    assert refused("HTTP 401: Unknown token: <가림>")
    assert not refused("could not reach Impala (asked 3 coordinator(s)): timed out")
    # the server's account is not registered as a proxy user: every user would get this, so it is a fault of the set-up
    assert not refused("Impala does not let this server act for analyst: register the server's account. User 'svc' is not authorized to delegate to 'analyst'")


def test_with_nothing_typed_nothing_is_sent(knox_server):
    """Seen on a server: the command was pasted with a line break after it, the empty line became the user id, and a
    sign-in with no name went to the server."""
    for typed, more in (("\n\n\n\n", ()), ("analyst\n\n", ()), ("\n", ("--knox-token",))):
        done = checked(knox_server.url, typed, *more)
        assert done.returncode == 2 and "아무것도 보내지 않았습니다" in done.stdout
    assert knox_server.got == []
