from importlib.util import find_spec


def test_orjson_is_not_installed():
    # anki depends on orjson, so a lockfile update could bring its unfixed advisories back.
    assert find_spec("orjson") is None
