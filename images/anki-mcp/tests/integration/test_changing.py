"""Edits and deletes reach the phone with an ordinary sync."""

import pytest

from anki_mcp.collection import Required


@pytest.fixture
def seeded(phone):
    """Two notes, studied on the phone, so there is scheduling to lose."""
    phone.ids = {
        "hola": phone.add_note("Spanish", "hola", "hello"),
        "hablar": phone.add_note("Spanish::Verbs", "hablar", "to speak"),
    }
    phone.col.tags.bulk_add(list(phone.ids.values()), "old keep")
    phone.col.sched.set_due_date(phone.col.find_cards(""), "5")
    phone.replace_server_collection()
    return phone


def sync_normally(phone):
    assert phone.sync() not in (Required.FULL_SYNC, Required.FULL_DOWNLOAD)


def due_dates(phone, note_id):
    return [(card.due, card.ivl) for card in phone.col.get_note(note_id).cards()]


@pytest.mark.tool("update_note")
def test_edit_reaches_the_phone_and_keeps_scheduling(seeded, mcp):
    note_id = seeded.ids["hola"]
    before = due_dates(seeded, note_id)
    mcp.call("update_note", id=note_id, fields={"Back": "hi"})
    sync_normally(seeded)
    assert seeded.col.get_note(note_id)["Back"] == "hi"
    assert due_dates(seeded, note_id) == before


@pytest.mark.tool("update_note")
def test_edit_starts_from_the_phones_latest_version(seeded, mcp):
    note_id = seeded.ids["hola"]
    mcp.call("list_decks")
    note = seeded.col.get_note(note_id)
    note["Front"] = "¡hola!"
    seeded.col.update_note(note)
    seeded.sync()

    assert mcp.call("update_note", id=note_id, fields={"Back": "hi"})["fields"] == {"Front": "¡hola!", "Back": "hi"}


@pytest.mark.tool("delete_notes")
def test_deleted_notes_leave_the_phone(seeded, mcp):
    mcp.call("delete_notes", ids=[seeded.ids["hola"]])
    sync_normally(seeded)
    assert list(seeded.col.find_notes("")) == [seeded.ids["hablar"]]
    assert seeded.col.card_count() == 1


@pytest.mark.tool("rename_deck")
def test_renamed_deck_reaches_the_phone(seeded, mcp):
    deck_id = seeded.col.decks.id_for_name("Spanish")
    mcp.call("rename_deck", deck_id=deck_id, name="Español")
    sync_normally(seeded)
    assert seeded.col.decks.name(deck_id) == "Español"
    assert list(seeded.col.find_notes("deck:Español::Verbs")) == [seeded.ids["hablar"]]


@pytest.mark.tool("delete_deck")
def test_deleted_deck_leaves_the_phone(seeded, mcp):
    mcp.call("delete_deck", deck_id=seeded.col.decks.id_for_name("Spanish::Verbs"), delete_cards=True)
    sync_normally(seeded)
    assert seeded.col.decks.id_for_name("Spanish::Verbs") is None
    assert list(seeded.col.find_notes("")) == [seeded.ids["hola"]]


@pytest.mark.tool("add_tags")
@pytest.mark.tool("remove_tags")
def test_tag_changes_reach_the_phone(seeded, mcp):
    note_id = seeded.ids["hola"]
    mcp.call("add_tags", note_ids=[note_id], tags=["new"])
    mcp.call("remove_tags", note_ids=[note_id], tags=["old"])
    sync_normally(seeded)
    assert seeded.col.get_note(note_id).tags == ["keep", "new"]
    assert seeded.col.get_note(seeded.ids["hablar"]).tags == ["keep", "old"]
