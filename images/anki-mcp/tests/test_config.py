import pytest

from anki_mcp.config import (
    ConfigError,
    Login,
    Settings,
    derive_sync_key,
    parse_endpoint,
    parse_login,
    parse_sync_key,
    read_mcp_token,
)

KEY = "a" * 40


def test_login_splits_at_first_colon():
    login = parse_login("alice:pa:ss")
    assert (login.username, login.password) == ("alice", "pa:ss")


@pytest.mark.parametrize("value", ["alice", ":secret", "alice:", ""])
def test_login_rejects_bad_format(value):
    with pytest.raises(ConfigError, match="name:password"):
        parse_login(value)


def test_login_repr_hides_password():
    assert "secret" not in repr(parse_login("alice:secret"))


def test_derived_key_is_sha1_of_name_and_password():
    # The sync server derives its session key the same way (rslib derive_hkey).
    assert derive_sync_key(Login("alice", "not-a-secret")) == "1d237dcf7a26462a579b6fca91a4e204314c0b1f"


def test_sync_key_accepts_hex_and_strips_a_newline():
    assert parse_sync_key(KEY + "\n") == KEY


@pytest.mark.parametrize("value", ["", "abc", "A" * 40, "g" * 40, "a" * 41])
def test_sync_key_rejects_bad_format_without_echoing_it(value):
    with pytest.raises(ConfigError, match="40 lowercase hex") as error:
        parse_sync_key(value)
    assert value not in str(error.value) or value == ""


def test_endpoint_gets_trailing_slash():
    assert parse_endpoint("http://anki:8080") == "http://anki:8080/"


@pytest.mark.parametrize("value", ["ftp://anki/", "anki:8080", "http://"])
def test_endpoint_rejects_non_http(value):
    with pytest.raises(ConfigError):
        parse_endpoint(value)


@pytest.mark.parametrize("value", ["http://alice:pw@anki:8080/", "http://alice@anki:8080/"])
def test_endpoint_rejects_a_login_in_the_url(value):
    with pytest.raises(ConfigError, match="must not contain a login") as error:
        parse_endpoint(value)
    assert "alice" not in str(error.value)


def test_settings_name_missing_variables():
    with pytest.raises(ConfigError, match="ANKI_SYNC_ENDPOINT, ANKI_SYNC_HKEY"):
        Settings.from_env({})


def test_settings_repr_hides_the_key():
    settings = Settings.from_env({"ANKI_SYNC_ENDPOINT": "http://anki:8080", "ANKI_SYNC_HKEY": KEY})
    assert KEY not in repr(settings)


def test_mcp_token_strips_a_newline():
    assert read_mcp_token({"ANKI_MCP_TOKEN": "t" * 32 + "\n"}) == "t" * 32


@pytest.mark.parametrize("env", [{}, *({"ANKI_MCP_TOKEN": v} for v in ("", "t" * 31, "t" * 32 + " t", "é" * 32))])
def test_mcp_token_rejects_missing_or_weak_values_without_echoing_them(env):
    with pytest.raises(ConfigError, match="ANKI_MCP_TOKEN must be") as error:
        read_mcp_token(env)
    assert not env.get("ANKI_MCP_TOKEN") or env["ANKI_MCP_TOKEN"] not in str(error.value)


def test_settings_do_not_need_the_mcp_token():
    """The backup job reads Settings and never gets the token."""
    Settings.from_env({"ANKI_SYNC_ENDPOINT": "http://anki:8080", "ANKI_SYNC_HKEY": KEY})
