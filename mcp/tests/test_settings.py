from cloudera_mcp.settings import RENAMED_SETTINGS, Settings, env_value, load_env_file


def test_defaults_report_missing_settings():
    problems = Settings().check()
    assert any("KNOX_JWKS_URL" in p for p in problems)
    assert any("KRB_KEYTAB" in p for p in problems)
    assert any("at least one of" in p for p in problems)


def test_valid_basic_ldap_configuration(monkeypatch):
    monkeypatch.setenv("CALLER_AUTH", "knox, ldap")
    monkeypatch.setenv("KNOX_JWKS_URL", "https://knox/jwks.json")
    monkeypatch.setenv("LDAP_URL", "ldaps://ipa:636")
    monkeypatch.setenv("LDAP_USER_DN_PATTERN", "uid={user},cn=users,dc=x")
    monkeypatch.setenv("BACKEND_AUTH", "basic")
    monkeypatch.setenv("BACKEND_USER", "svc")
    monkeypatch.setenv("BACKEND_PASSWORD", "pw")
    monkeypatch.setenv("IMPALA_HOSTS", "a, b")
    settings = Settings()
    assert settings.check() == []
    assert settings.caller_auth == ["knox", "ldap"]
    assert settings.impala_hosts == ["a", "b"]


def test_none_mode_must_be_alone_and_named(monkeypatch):
    monkeypatch.setenv("CALLER_AUTH", "none,ldap")
    problems = Settings().check()
    assert any("cannot be combined" in p for p in problems)
    assert any("DEV_USER" in p for p in problems)


def test_password_file_and_repr_hides_secret(monkeypatch, tmp_path):
    secret = tmp_path / "pw"
    secret.write_text("s3cret\n")
    monkeypatch.setenv("BACKEND_PASSWORD_FILE", str(secret))
    settings = Settings()
    assert settings.backend_password == "s3cret"
    assert "s3cret" not in repr(settings)


def test_env_file_does_not_override_environment(monkeypatch, tmp_path):
    env = tmp_path / "env"
    env.write_text("# comment\nMCP_HOST=0.0.0.0\nDEV_USER='quoted'\n")
    monkeypatch.setenv("MCP_HOST", "10.0.0.1")
    load_env_file(str(env))
    settings = Settings()
    assert settings.host == "10.0.0.1"
    assert settings.dev_user == "quoted"


def test_ldap_without_tls_warns_when_exposed(monkeypatch):
    monkeypatch.setenv("CALLER_AUTH", "ldap")
    monkeypatch.setenv("MCP_HOST", "0.0.0.0")
    assert any("clear text" in w for w in Settings().warnings())
    for local in ("127.0.0.1", "localhost", "::1"):          # this machine only, by any of its names
        monkeypatch.setenv("MCP_HOST", local)
        assert not any("clear text" in w for w in Settings().warnings())


def test_a_setting_under_its_old_name_stops_the_server_and_names_the_new_one(monkeypatch):
    for old, new in RENAMED_SETTINGS.items():
        monkeypatch.setenv(old, "5")
        assert any(problem.startswith(f"{old} is now called {new}") for problem in Settings().check())
        monkeypatch.delenv(old)
    assert not any("is now called" in problem for problem in Settings().check())


def test_a_comment_after_a_value_is_not_part_of_the_value():
    for written, means in (("28000                   # HiveServer2 HTTP port", "28000"), ("true # false runs as the server", "true"),
                           ("                    # set if the topology has one", ""), ("", ""), ("'quoted # kept'  # note", "quoted # kept"),
                           ('"a b"', "a b"), ("https://host/page#top", "https://host/page#top"),
                           ("uid={user},cn=users,dc=example,dc=com", "uid={user},cn=users,dc=example,dc=com"),
                           ("REQUEST_POOL=analysts,MEM_LIMIT=4g   # sent with every statement", "REQUEST_POOL=analysts,MEM_LIMIT=4g")):
        assert env_value(written) == means
