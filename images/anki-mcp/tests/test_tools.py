import asyncio
import re
from pathlib import Path

import pytest
import yaml
from mcp.server.mcpserver.exceptions import ToolError

from anki_mcp.collection import AnkiStore, SyncFailed
from anki_mcp.server import build_server

# Every tool the server offers. Adding or removing one means updating this list and the gateway allowlist.
READ_TOOLS = {"list_decks", "search_notes", "get_notes", "list_note_types", "list_tags"}
WRITE_TOOLS = {"create_deck", "add_notes"}
EXPECTED_TOOLS = READ_TOOLS | WRITE_TOOLS

GATEWAY_BACKEND = Path(__file__).parents[3] / "infrastructure/kubernetes/agentgateway/gateway/anki-mcp.yaml"


def no_sync(col):
    pass


@pytest.fixture
def store(tmp_path):
    store = AnkiStore(tmp_path / "collection.anki2", no_sync, no_sync)
    yield store
    store.close()


def tool_names(server):
    return {tool.name for tool in asyncio.run(server.list_tools())}


def test_tool_list(store):
    assert tool_names(build_server(store)) == EXPECTED_TOOLS


def test_only_read_tools_are_marked_read_only(store):
    tools = asyncio.run(build_server(store).list_tools())
    assert {tool.name for tool in tools if tool.annotations.read_only_hint} == READ_TOOLS


def test_gateway_allowlist_matches_tool_list():
    """Reader keys get only the read tools; editor keys get every tool."""
    backend = next(doc for doc in yaml.safe_load_all(GATEWAY_BACKEND.read_text()) if doc["kind"] == "AgentgatewayBackend")
    allowed = {"reader": set(), "editor": set()}
    for expression in backend["spec"]["policies"]["mcp"]["authorization"]["policy"]["matchExpressions"]:
        access, tools = expression.split(" && mcp.tool.name in ")
        for role in re.findall(r'"([a-z]+)"', access):
            allowed[role] |= set(re.findall(r'"([a-z_]+)"', tools))
    assert allowed == {"reader": READ_TOOLS, "editor": EXPECTED_TOOLS}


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

    store = AnkiStore(tmp_path / "collection.anki2", fail, no_sync)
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
    assert note["preview"] == "hola | hello"
    [long] = call(store, "search_notes", query="deck:Spanish", offset=1)["notes"]
    assert long["preview"] == "x" * 119 + "…"


def test_search_notes_pages_cover_every_match_once(store):
    with store.synced() as col:
        ids = [add_note(col, "Spanish", f"word {n}", "").id for n in range(5)]
    pages = [call(store, "search_notes", query="deck:Spanish", limit=2, offset=offset) for offset in (0, 2, 4, 6)]
    assert [note["id"] for page in pages for note in page["notes"]] == sorted(ids)
    assert [len(page["notes"]) for page in pages] == [2, 2, 1, 0]
    assert {page["total"] for page in pages} == {5}


def test_search_notes_preview_explains_a_vague_sort_field(store):
    with store.synced() as col:
        add_note(col, "Poems", "13", "<div>First line</div><div>Second line</div>")
        add_note(col, "Maps", '<img src="001.png">', "Portugal")
    [poem] = call(store, "search_notes", query="deck:Poems")["notes"]
    [image] = call(store, "search_notes", query="deck:Maps")["notes"]
    assert poem["preview"].startswith("13 | First line")
    assert image["preview"] == "001.png | Portugal"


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


def test_get_notes_returns_the_rest_when_an_id_is_missing(store):
    with store.synced() as col:
        note = add_note(col, "Spanish", "hola", "hello")
    result = call(store, "get_notes", ids=[42, note.id])
    assert [n["id"] for n in result["notes"]] == [note.id]
    assert result["missing_ids"] == [42]


@pytest.mark.parametrize("ids", [[], list(range(1, 102))], ids=["none", "over 100"])
def test_get_notes_limits_ids(store, ids):
    with pytest.raises(ToolError):
        call(store, "get_notes", ids=ids)


def test_create_deck_creates_parents_and_is_idempotent(store):
    deck = call(store, "create_deck", name="Spanish::Verbs")
    assert (deck["name"], deck["created"]) == ("Spanish::Verbs", True)
    # Anki matches deck names without case.
    assert call(store, "create_deck", name="spanish::verbs") == deck | {"created": False}
    assert [d["name"] for d in call(store, "list_decks")["decks"]] == ["Spanish", "Spanish::Verbs"]


@pytest.mark.parametrize("name", ["", "  ", "Spanish::", "Spanish::::Verbs"])
def test_create_deck_rejects_blank_levels(store, name):
    with pytest.raises(ToolError, match="needs a name"):
        call(store, "create_deck", name=name)


def test_create_deck_refuses_a_child_of_a_filtered_deck(store):
    with store.synced() as col:
        col.decks.new_filtered("Cram")
    with pytest.raises(ToolError, match="can not have child decks") as error:
        call(store, "create_deck", name="Cram::Verbs")
    # A ToolError cause means tool_errors() converted it. Other errors are wrapped as they are.
    assert isinstance(error.value.__cause__, ToolError)


def basic(front, back="", **extra):
    return {"note_type": "Basic", "fields": {"Front": front, "Back": back}, **extra}


def test_add_notes_returns_ids_in_order_and_counts_cards(store):
    deck = call(store, "create_deck", name="Spanish")
    reversed_note = basic("adiós", "goodbye") | {"note_type": "Basic (and reversed card)"}
    result = call(store, "add_notes", deck_id=deck["id"], notes=[basic("hola", "hello", tags=["greeting"]), reversed_note])
    assert result["card_count"] == 3
    first, second = call(store, "get_notes", ids=result["ids"])["notes"]
    assert (first["fields"], first["tags"], first["decks"]) == ({"Front": "hola", "Back": "hello"}, ["greeting"], ["Spanish"])
    assert second["fields"]["Front"] == "adiós"


@pytest.mark.parametrize(
    ("note", "message"),
    [
        (basic("hola"), "same Front"),
        (basic("<b>hola</b>"), "same Front"),
        (basic(" "), "Front is empty"),
        (basic("{{c1::hola}}"), "not a cloze note type"),
        ({"note_type": "Cloze", "fields": {"Text": "hola"}}, "needs a cloze deletion"),
        ({"note_type": "Nope", "fields": {}}, "No note type named Nope"),
        ({"note_type": "Basic", "fields": {"Frnt": "hola"}}, "no field Frnt. Its fields: Front, Back"),
        (basic("new"), "repeats an earlier note"),
        # Anki matches note type names without case.
        (basic("new") | {"note_type": "basic"}, "repeats an earlier note"),
        (basic("other", tags=["two words"]), "pattern"),
        (basic("other", deck="Spanish"), "Extra inputs"),
    ],
)
def test_add_notes_adds_nothing_if_one_note_is_bad(store, note, message):
    with store.synced() as col:
        add_note(col, "Spanish", "hola", "hello")
        deck_id = col.decks.id_for_name("Spanish")
    with pytest.raises(ToolError, match=message):
        call(store, "add_notes", deck_id=deck_id, notes=[basic("new"), note])
    assert call(store, "search_notes", query="")["total"] == 1


def test_add_notes_reports_every_problem(store):
    deck = call(store, "create_deck", name="Spanish")
    with pytest.raises(ToolError, match=r"(?s)Note 1: Front is empty.*Note 3: No note type"):
        call(store, "add_notes", deck_id=deck["id"], notes=[basic(""), basic("hola"), {"note_type": "Nope", "fields": {}}])


def test_add_notes_can_allow_duplicates(store):
    deck = call(store, "create_deck", name="Spanish")
    result = call(store, "add_notes", deck_id=deck["id"], notes=[basic("hola"), basic("hola")], allow_duplicates=True)
    assert len(set(result["ids"])) == 2


def test_add_notes_needs_a_normal_deck(store):
    with store.synced() as col:
        filtered = col.decks.new_filtered("Cram")
    with pytest.raises(ToolError, match="filtered deck"):
        call(store, "add_notes", deck_id=filtered, notes=[basic("hola")])
    with pytest.raises(ToolError, match="No deck with ID 42"):
        call(store, "add_notes", deck_id=42, notes=[basic("hola")])
