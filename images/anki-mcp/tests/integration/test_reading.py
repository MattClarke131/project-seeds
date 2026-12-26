"""Each tool's answer matches what the phone's own collection reports."""

import pytest


@pytest.fixture
def seeded(phone):
    phone.add_note("Spanish::Verbs", "hablar", "to speak")
    phone.add_note("Spanish", "hola", "hello")
    phone.add_note("Capitals", "France", "Paris", note_type="Basic (and reversed card)")
    col = phone.col
    col.tags.bulk_add(col.find_notes("deck:Spanish"), "lang::es")
    phone.replace_server_collection()
    return phone


@pytest.mark.tool("search_notes")
def test_search_notes_matches_the_phone(seeded, mcp):
    result = mcp.call("search_notes", query="tag:lang::es")
    assert result["total"] == 2
    assert {n["id"] for n in result["notes"]} == set(seeded.col.find_notes("tag:lang::es"))


@pytest.mark.tool("get_notes")
def test_get_notes_matches_the_phone(seeded, mcp):
    [note_id] = seeded.col.find_notes("France")
    [note] = mcp.call("get_notes", ids=[note_id])["notes"]
    expected = seeded.col.get_note(note_id)
    assert note["fields"] == dict(expected.items())
    assert note["note_type"] == "Basic (and reversed card)"
    assert sorted(note["card_ids"]) == sorted(expected.card_ids())
    assert note["decks"] == ["Capitals"]


@pytest.mark.tool("list_note_types")
def test_list_note_types_matches_the_phone(seeded, mcp):
    result = {t["name"]: t for t in mcp.call("list_note_types")["note_types"]}
    assert set(result) == {e.name for e in seeded.col.models.all_names_and_ids()}
    assert result["Basic"]["note_count"] == 2
    assert result["Basic (and reversed card)"]["templates"] == ["Card 1", "Card 2"]


@pytest.mark.tool("list_tags")
def test_list_tags_matches_the_phone(seeded, mcp):
    assert mcp.call("list_tags")["tags"] == seeded.col.tags.all()
