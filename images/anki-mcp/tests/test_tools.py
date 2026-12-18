import asyncio
import re
from pathlib import Path

import pytest
import yaml
from mcp.server.mcpserver.exceptions import ToolError

from anki_mcp.collection import AnkiStore, SyncFailed
from anki_mcp.server import build_server

# Every tool the server offers. Adding or removing one means updating this list and the gateway allowlist.
EXPECTED_TOOLS = {"list_decks"}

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
        raise SyncFailed("The sync server rejected the login in ANKI_SYNC_USER.")

    store = AnkiStore(tmp_path / "collection.anki2", fail)
    try:
        with pytest.raises(ToolError, match="rejected the login"):
            asyncio.run(build_server(store).call_tool("list_decks", {}))
    finally:
        store.close()
