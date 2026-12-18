import pytest


def deck_names(result):
    return [deck["name"] for deck in result["decks"]]


@pytest.mark.tool("list_decks")
def test_list_decks_sees_the_phones_decks(phone, mcp):
    phone.add_note("Spanish::Verbs", "hablar", "to speak")
    phone.add_note("Capitals", "France", "Paris")
    phone.replace_server_collection()

    assert deck_names(mcp.call("list_decks")) == ["Capitals", "Spanish", "Spanish::Verbs"]


@pytest.mark.tool("list_decks")
def test_list_decks_picks_up_later_changes(phone, mcp):
    phone.add_note("Capitals", "France", "Paris")
    phone.replace_server_collection()
    mcp.call("list_decks")

    phone.add_note("Spanish", "hola", "hello")
    phone.sync()

    assert deck_names(mcp.call("list_decks")) == ["Capitals", "Spanish"]
