import pytest

from anki_mcp.config import ConfigError, Settings, parse_endpoint, parse_login


def test_login_splits_at_first_colon():
    login = parse_login("alice:pa:ss")
    assert (login.username, login.password) == ("alice", "pa:ss")


@pytest.mark.parametrize("value", ["alice", ":secret", "alice:", ""])
def test_login_rejects_bad_format(value):
    with pytest.raises(ConfigError, match="name:password"):
        parse_login(value)


def test_login_repr_hides_password():
    assert "secret" not in repr(parse_login("alice:secret"))


def test_endpoint_gets_trailing_slash():
    assert parse_endpoint("http://anki:8080") == "http://anki:8080/"


@pytest.mark.parametrize("value", ["ftp://anki/", "anki:8080", "http://"])
def test_endpoint_rejects_non_http(value):
    with pytest.raises(ConfigError):
        parse_endpoint(value)


def test_settings_name_missing_variables():
    with pytest.raises(ConfigError, match="ANKI_SYNC_ENDPOINT, ANKI_SYNC_USER"):
        Settings.from_env({})
