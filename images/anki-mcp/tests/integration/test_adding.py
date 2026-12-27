"""What the tools add reaches the phone with an ordinary sync."""

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from anki_mcp.collection import Required


@pytest.fixture
def seeded(phone):
    phone.add_note("Capitals", "France", "Paris")
    phone.replace_server_collection()
    return phone


def basic(front, back, **extra):
    return {"note_type": "Basic", "fields": {"Front": front, "Back": back}, **extra}


@pytest.mark.tool("create_deck")
def test_created_deck_reaches_the_phone(seeded, mcp):
    deck = mcp.call("create_deck", name="Spanish::Verbs")
    assert seeded.sync() not in (Required.FULL_SYNC, Required.FULL_DOWNLOAD)
    assert seeded.col.decks.name(deck["id"]) == "Spanish::Verbs"


@pytest.mark.tool("add_notes")
def test_added_notes_reach_the_phone(seeded, mcp):
    deck = mcp.call("create_deck", name="Spanish")
    [note_id] = mcp.call("add_notes", deck_id=deck["id"], notes=[basic("hola", "hello", tags=["greeting"])])["ids"]

    assert seeded.sync() not in (Required.FULL_SYNC, Required.FULL_DOWNLOAD)
    note = seeded.col.get_note(note_id)
    assert (dict(note.items()), note.tags) == ({"Front": "hola", "Back": "hello"}, ["greeting"])
    assert [seeded.col.decks.name(card.did) for card in note.cards()] == ["Spanish"]
    # The phone's own card is still there.
    assert len(seeded.col.find_notes("France")) == 1


@pytest.mark.tool("add_notes")
def test_changes_from_both_sides_survive(seeded, mcp):
    deck = mcp.call("create_deck", name="Spanish")
    seeded.sync()
    seeded.add_note("Capitals", "Spain", "Madrid")
    mcp.call("add_notes", deck_id=deck["id"], notes=[basic("hola", "hello")])
    seeded.sync()

    assert len(seeded.col.find_notes("")) == 3
    assert mcp.call("search_notes", query="")["total"] == 3


@pytest.mark.tool("add_notes")
@pytest.mark.parametrize("same_millisecond", [False, True])
def test_change_is_dropped_when_the_collection_is_replaced_midway(seeded, mcp, monkeypatch, same_millisecond):
    deck_id = seeded.col.decks.id_for_name("Capitals")
    push = mcp.store._push

    def replace_then_push(col):
        seeded.pause()
        seeded.col.mod_schema(check=False)
        seeded.replace_server_collection()
        if same_millisecond:
            col.db.execute("update col set mod = ?", seeded.col.mod)
        push(col)

    monkeypatch.setattr(mcp.store, "_push", replace_then_push)
    with pytest.raises(ToolError, match="did not take the change" if same_millisecond else "was replaced"):
        mcp.call("add_notes", deck_id=deck_id, notes=[basic("Spain", "Madrid")])
    # The next call starts from the server's copy, without the dropped note.
    assert mcp.call("search_notes", query="")["total"] == 1


@pytest.mark.tool("create_deck")
def test_change_made_in_the_same_millisecond_as_the_sync_is_saved(seeded, mcp):
    with mcp.store.changing() as col:
        synced_mod = col.mod
        col.decks.id("Spanish")
        col.db.execute("update col set mod = ?", synced_mod)
    seeded.sync()
    assert seeded.col.decks.id_for_name("Spanish") is not None


@pytest.mark.tool("create_deck")
def test_change_left_by_a_crash_never_reaches_the_phone(seeded, mcp):
    # An unpushed change on disk, as when the process dies before the second sync.
    with mcp.store.synced() as col:
        col.decks.id("Spanish")
    mcp.store.close()

    assert "Spanish" not in [deck["name"] for deck in mcp.call("list_decks")["decks"]]
    seeded.sync()
    assert seeded.col.decks.id_for_name("Spanish") is None
