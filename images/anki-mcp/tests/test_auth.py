"""The bearer token check, over HTTP as the gateway calls it."""

import pytest
from starlette.testclient import TestClient

from anki_mcp.collection import AnkiStore
from anki_mcp.server import build_app
from test_tools import EXPECTED_TOOLS

TOKEN = "test-token-" + "x" * 32
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
HEADERS = {
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-11-25",
}


@pytest.fixture
def client(tmp_path):
    store = AnkiStore(tmp_path / "collection.anki2", lambda col: None, lambda col: None)
    with TestClient(build_app(store, TOKEN)) as client:
        yield client
    store.close()


def list_tools(client, authorization=None):
    headers = HEADERS | ({"Authorization": authorization} if authorization is not None else {})
    return client.post("/mcp", json=LIST_TOOLS, headers=headers)


@pytest.mark.parametrize(
    "authorization",
    [None, "", "Bearer", "Bearer ", "Bearer wrong", f"Bearer {TOKEN}x", f"Bearer {TOKEN[:-1]}", TOKEN, f"Basic {TOKEN}"],
)
def test_mcp_refuses_a_missing_or_wrong_token(client, authorization):
    response = list_tools(client, authorization)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert "list_decks" not in response.text


def test_mcp_refuses_a_non_ascii_token(client):
    assert list_tools(client, "Bearer é".encode()).status_code == 401


def test_mcp_accepts_the_token(client):
    response = list_tools(client, f"Bearer {TOKEN}")
    assert response.status_code == 200
    for tool in EXPECTED_TOOLS:
        assert f'"{tool}"' in response.text


def test_health_needs_no_token(client):
    response = client.get("/health")
    assert (response.status_code, response.text) == (200, "ok")


@pytest.mark.parametrize("path", ["/", "/health/", "/mcp/", "/anything"])
def test_other_paths_are_closed(client, path):
    assert client.get(path, follow_redirects=False).status_code == 401
