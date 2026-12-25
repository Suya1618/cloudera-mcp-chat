import pytest

from cloudera_mcp.settings import Settings
from cloudera_mcp.clients.impala import Impala
from cloudera_mcp.errors import QueryRejected
from cloudera_mcp.sql.guard import check_identifier, check_read_only, kind


@pytest.mark.parametrize("sql", ["select 1", "  WITH t AS (select 1) select * from t;", "show tables", "DESCRIBE a.b",
                                 "explain select 1", "-- note\nselect ';' as x", "/* c */ select 1"])
def test_read_only_accepts(sql):
    assert check_read_only(sql)


@pytest.mark.parametrize("sql", ["", "drop table t", "insert into t values (1)", "select 1; drop table t",
                                 "/* select */ delete from t", "-- select\nupdate t set a=1", "refresh t", ";",
                                 "values (1, 2)", "(select 1)", "set mem_limit=1g", "use other_db"])
def test_read_only_rejects(sql):
    with pytest.raises(QueryRejected):
        check_read_only(sql)


@pytest.mark.parametrize("sql", ["WITH x AS (SELECT 1 AS a) INSERT INTO db.t SELECT a FROM x",
                                 "with x as (select 1 a) upsert into db.t select a from x",
                                 "WITH x AS (SELECT 1) /* note */ INSERT OVERWRITE db.t SELECT * FROM x",
                                 "with x as (select 1) insert\ninto db.t select * from x"])
def test_a_statement_that_starts_like_a_query_and_writes_is_refused(sql):
    with pytest.raises(QueryRejected) as error:
        check_read_only(sql)
    assert error.value.code == "query.read_only"


@pytest.mark.parametrize("sql", ["SELECT truncate(amount, 2) FROM db.t",                 # a function, not TRUNCATE TABLE
                                 "SELECT 'insert into t' AS note, `update`, t.`delete` FROM db.t",
                                 "select*from db.t where memo = 'drop table x; --'",
                                 "WITH x AS (SELECT 1) SELECT * FROM x", "show create table db.t",
                                 "explain insert into db.t select 1"])              # EXPLAIN plans, it does not run
def test_words_inside_quotes_and_function_names_do_not_make_a_query_a_write(sql):
    assert check_read_only(sql) == sql


def test_the_statement_is_sent_as_the_caller_wrote_it():
    # the old check cut "comments" out of the text with a pattern, and so cut them out of quoted values too
    assert check_read_only("SELECT '--메모' AS note, name FROM db.t") == "SELECT '--메모' AS note, name FROM db.t"
    assert check_read_only("SELECT 'a /* b */ c' AS s FROM db.t") == "SELECT 'a /* b */ c' AS s FROM db.t"
    assert check_read_only("/* lead */ -- why\n  select 1 /* inner */ + 1 ; ; -- tail\n") == "select 1 /* inner */ + 1"
    assert kind("  /* c */ SELECT*FROM t") == "select" and kind("With x as (select 1) select 1") == "with" and kind(" ") == ""


@pytest.mark.parametrize("sql", ["select 'abc", "select `abc", "select 1 /* open"])
def test_a_statement_with_an_open_quote_or_comment_is_refused_with_its_own_code(sql):
    with pytest.raises(QueryRejected) as error:
        check_read_only(sql)
    assert error.value.code == "query.unreadable" and str(error.value).startswith("refused[query.unreadable]: ")


@pytest.mark.parametrize("name", ["sales", "T1", "_x"])
def test_identifier_ok(name):
    assert check_identifier(name, "table") == name


@pytest.mark.parametrize("name", ["", "a.b", "a`; drop", "1abc", "a b", "a-b"])
def test_identifier_rejected(name):
    with pytest.raises(QueryRejected):
        check_identifier(name, "table")


def test_http_path_carries_the_user(monkeypatch):
    settings = Settings()
    assert Impala(settings).http_path("advisor") == "cliservice?doAs=advisor"
    assert Impala(settings).http_path("a&b=c") == "cliservice?doAs=a%26b%3Dc"
    settings.impersonate = False
    assert Impala(settings).http_path("advisor") == "cliservice"


class _Cursor:
    """A cursor that fails with a message, or answers with rows."""

    def __init__(self, message="", rows=(), columns=("a",)):
        self.message, self.rows, self.description = message, list(rows), [(name,) for name in columns]
        self.executed, self.closed = [], False

    def execute(self, sql, configuration=None):
        self.executed.append((sql, configuration))
        if self.message:
            raise Exception(self.message)

    def fetchmany(self, count):
        return self.rows[:count]

    def close(self):
        self.closed = True


class _Connection:
    def __init__(self, cursor=None, down=""):
        self._cursor, self.down, self.closed = cursor, down, False

    def cursor(self):
        if self.down:
            raise OSError(self.down)   # over HTTP a coordinator that is down only shows when the session opens
        return self._cursor

    def close(self):
        self.closed = True


def impala_with(monkeypatch, cursor, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    impala = Impala(Settings())
    connection = _Connection(cursor)
    monkeypatch.setattr(impala, "open_session", lambda user: (connection, cursor))
    return impala, connection


UNKNOWN = ("Query 7d48 failed:\nAuthorizationException: User 'analyst' does not have privileges to SELECT functions in: "
           "sales.date_format\n\n")
DENIED = "Query 1 failed:\nAuthorizationException: User 'advisor' does not have privileges to execute 'SELECT' on: sales.staff\n"
EXPIRED = "Query 1249:eb47 failed:\nQuery 1249:eb47 expired due to execution time limit of 120s000ms\n"


def test_an_unknown_function_is_reported_as_a_statement_error(monkeypatch):
    impala, _ = impala_with(monkeypatch, _Cursor(UNKNOWN))
    with pytest.raises(RuntimeError) as raised:
        impala.run("analyst", "SELECT date_format(issued_dt, 'yyyy-MM') FROM t", 10)
    text = str(raised.value)
    assert "date_format() is not an Impala built-in function" in text
    assert "privileges" not in text.lower() and "authorizationexception" not in text.lower()


def test_a_real_permission_error_is_passed_on_as_it_was(monkeypatch):
    impala, connection = impala_with(monkeypatch, _Cursor(DENIED))
    with pytest.raises(Exception) as raised:
        impala.run("advisor", "SELECT * FROM sales.staff", 10)
    assert str(raised.value) == DENIED and connection.closed


def test_the_cluster_is_told_when_to_stop_a_statement_and_a_stopped_one_is_said_plainly(monkeypatch):
    cursor = _Cursor(rows=[(1,), (2,), (3,)])
    impala, connection = impala_with(monkeypatch, cursor, IMPALA_TIMEOUT_SECONDS="90")
    result = impala.run("advisor", "select a from t", 2)
    assert cursor.executed == [("select a from t", {"EXEC_TIME_LIMIT_S": "90"})]
    assert result["rows"] == [[1], [2]] and result["row_count"] == 2 and result["truncated"] is True
    assert cursor.closed and connection.closed

    impala, _ = impala_with(monkeypatch, _Cursor(), IMPALA_QUERY_OPTIONS="exec_time_limit_s=0, request_pool = analysts ,MEM_LIMIT=4g")
    assert impala.options == {"EXEC_TIME_LIMIT_S": "0", "REQUEST_POOL": "analysts", "MEM_LIMIT": "4g"}

    impala, _ = impala_with(monkeypatch, _Cursor(EXPIRED))
    with pytest.raises(QueryRejected) as raised:
        impala.run("advisor", "select count(*) from big", 10)
    assert raised.value.code == "query.timeout" and str(raised.value).startswith("refused[query.timeout]: ")

    # Impala may run out of time only when the rows are asked for (seen on Impala 4.5 with `select sleep(6000)`)
    slow = _Cursor(rows=[(1,)])

    def expires_while_reading(count):
        raise Exception(EXPIRED)
    slow.fetchmany = expires_while_reading
    impala, connection = impala_with(monkeypatch, slow)
    with pytest.raises(QueryRejected) as raised:
        impala.run("advisor", "select sleep(6000)", 10)
    assert raised.value.code == "query.timeout" and slow.closed and connection.closed


def test_the_next_coordinator_is_asked_when_one_does_not_open_a_session(monkeypatch):
    monkeypatch.setenv("IMPALA_HOSTS", "c1,c2,c3")
    impala = Impala(Settings())
    cursor, asked = _Cursor(rows=[(1,)]), []

    def connect(host, user):
        asked.append(host)
        return _Connection(cursor, down="Connection refused" if host in impala.down else "")

    monkeypatch.setattr(impala, "_connect", connect)
    impala.down = {"c1"}
    assert impala.run("advisor", "select 1", 5)["rows"] == [[1]] and asked == ["c1", "c2"]
    asked.clear()
    assert impala.run("advisor", "select 1", 5)["rows"] == [[1]] and asked == ["c3"]   # the turn moves on
    impala.down = {"c1", "c2", "c3"}
    with pytest.raises(RuntimeError, match=r"could not reach Impala \(asked 3 coordinator\(s\)\): Connection refused"):
        impala.run("advisor", "select 1", 5)


def test_a_server_that_may_not_act_for_the_user_says_which_setting_is_missing(monkeypatch):
    monkeypatch.setenv("IMPALA_HOSTS", "c1,c2")
    impala, asked = Impala(Settings()), []

    def connect(host, user):
        asked.append(host)
        return _Connection(down="User 'svc' is not authorized to delegate to 'advisor'.")

    monkeypatch.setattr(impala, "_connect", connect)
    with pytest.raises(RuntimeError, match="authorized_proxy_user_config"):
        impala.run("advisor", "select 1", 5)
    assert asked == ["c1"]   # the other coordinator would say the same
