import asyncio
import re
from pathlib import Path

import pytest
import yaml
from mcp.server.mcpserver.exceptions import ToolError

from anki_mcp.collection import AnkiStore, SyncFailed
from anki_mcp.server import build_server

# Every tool the server offers. Adding or removing one means updating this list and the gateway allowlist.
EXPECTED_TOOLS = {"list_decks", "search_notes", "get_notes", "list_note_types", "list_tags"}

GATEWAY_BACKEND = Path(__file__).parents[3] / "infrastructure/kubernetes/agentgateway/gateway/anki-mcp.yaml"


def no_sync(col):
    pass


@pytest.fixture
def store(tmp_path):
    store = AnkiStore(tmp_path / "collection.anki2", no_sync)
    yield store
    store.close()


def tool_names(server):
    return {tool.name for tool in asyncio.run(server.list_tools())}


def test_tool_list(store):
    assert tool_names(build_server(store)) == EXPECTED_TOOLS


def test_gateway_allowlist_matches_tool_list(store):
    backend = next(doc for doc in yaml.safe_load_all(GATEWAY_BACKEND.read_text()) if doc["kind"] == "AgentgatewayBackend")
    [expression] = backend["spec"]["policies"]["mcp"]["authorization"]["policy"]["matchExpressions"]
    allowlist = set(re.findall(r'"([a-z_]+)"', expression.split(" in ", 1)[1]))
    assert allowlist == tool_names(build_server(store))


def test_list_decks_returns_ids_and_names(store):
    with store.synced() as col:
        spanish = col.decks.id("Spanish")
        verbs = col.decks.id("Spanish::Verbs")
    result = asyncio.run(build_server(store).call_tool("list_decks", {}))
    # The empty Default deck is hidden, as in Anki's own deck list.
    assert result.structured_content == {
        "decks": [{"id": spanish, "name": "Spanish"}, {"id": verbs, "name": "Spanish::Verbs"}]
    }


def test_list_decks_reports_sync_failure(tmp_path):
    def fail(col):
        raise SyncFailed("The sync server rejected the key in ANKI_SYNC_HKEY.")

    store = AnkiStore(tmp_path / "collection.anki2", fail)
    try:
        with pytest.raises(ToolError, match="rejected the key"):
            asyncio.run(build_server(store).call_tool("list_decks", {}))
    finally:
        store.close()


def add_note(col, deck, front, back, tags=()):
    note = col.new_note(col.models.by_name("Basic"))
    note["Front"], note["Back"] = front, back
    note.tags = list(tags)
    col.add_note(note, col.decks.id(deck))
    return note


def call(store, tool, **arguments):
    return asyncio.run(build_server(store).call_tool(tool, arguments)).structured_content


def test_search_notes_previews_plain_text_and_counts_past_the_limit(store):
    with store.synced() as col:
        add_note(col, "Spanish", "<b>hola</b>", "hello")
        add_note(col, "Spanish", "x" * 300, "long")
    result = call(store, "search_notes", query="deck:Spanish", limit=1)
    assert result["total"] == 2
    [note] = result["notes"]
    assert set(note) == {"id", "note_type", "preview", "tags"}
    assert note["preview"] in ("hola", "x" * 119 + "…")


def test_search_notes_rejects_bad_syntax(store):
    with pytest.raises(ToolError):
        call(store, "search_notes", query="deck:(")


def test_get_notes_returns_fields_tags_and_decks(store):
    with store.synced() as col:
        note = add_note(col, "Spanish::Verbs", "hablar", "to speak", tags=["verb"])
    [result] = call(store, "get_notes", ids=[note.id])["notes"]
    assert result == {
        "id": note.id,
        "note_type": "Basic",
        "fields": {"Front": "hablar", "Back": "to speak"},
        "tags": ["verb"],
        "decks": ["Spanish::Verbs"],
        "card_ids": [c.id for c in note.cards()],
    }


def test_get_notes_names_a_missing_id(store):
    with pytest.raises(ToolError, match="No note with ID 42"):
        call(store, "get_notes", ids=[42])


def test_get_notes_limits_ids(store):
    with pytest.raises(ToolError):
        call(store, "get_notes", ids=list(range(1, 102)))
