"""The monitoring port, and the metrics it serves."""

import asyncio
import logging
import socket
import threading
import time

import pytest
import uvicorn
from mcp.server.mcpserver.exceptions import ToolError
from starlette.testclient import TestClient

from anki_mcp.collection import AnkiStore, SyncFailed
from anki_mcp.metrics import Metrics
from anki_mcp.monitoring import SELF_CHECK_PATH, build_monitoring_app, hide_routine_requests, start_monitoring
from anki_mcp.server import build_app, build_server

TOKEN = "test-token-" + "x" * 32


def no_sync(col):
    pass


@pytest.fixture
def metrics():
    return Metrics()


@pytest.fixture
def make_store(tmp_path, metrics):
    stores = []

    def make(sync=no_sync, push=no_sync):
        path = tmp_path / str(len(stores)) / "collection.anki2"
        stores.append(AnkiStore(path, metrics.count_syncs(sync), metrics.count_syncs(push)))
        return stores[-1]

    yield make
    for store in stores:
        store.close()


@pytest.fixture
def listener():
    """A bound port. Until something accepts on it, connections open but nothing answers, like a hung server."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        yield s


def health(metrics, port):
    return TestClient(build_monitoring_app(metrics, port)).get("/health").status_code


def test_health_follows_the_mcp_port(metrics, make_store, listener):
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(build_app(make_store(), TOKEN), log_config=None))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        assert health(metrics, port) == 200
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    assert health(metrics, port) == 503


def test_health_fails_if_the_mcp_port_hangs(metrics, listener):
    assert health(metrics, listener.getsockname()[1]) == 503


@pytest.mark.parametrize(
    ("path", "status", "logged"),
    [
        (SELF_CHECK_PATH, 401, False),
        ("/health", 200, False),
        ("/metrics", 200, False),
        ("/health", 503, True),
        ("/metrics", 401, True),
        ("/mcp", 200, True),
        ("/mcp", 401, True),
    ],
)
def test_only_routine_requests_stay_out_of_the_access_log(path, status, logged):
    args = ("127.0.0.1:1", "GET", path, "1.1", status)
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', args, None)
    assert hide_routine_requests(record) is logged


def test_monitoring_leaves_the_access_log_on(metrics, monkeypatch):
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets: sockets[0].close())
    access_log = logging.getLogger("uvicorn.access")
    try:
        start_monitoring(metrics, 0, 1)
        assert access_log.propagate
    finally:
        access_log.removeFilter(hide_routine_requests)


def test_a_taken_monitoring_port_stops_the_server(metrics):
    access_log = logging.getLogger("uvicorn.access")
    with socket.create_server(("0.0.0.0", 0)) as taken:
        try:
            with pytest.raises(SystemExit):
                start_monitoring(metrics, taken.getsockname()[1], 1)
        finally:
            access_log.removeFilter(hide_routine_requests)


def calls(metrics, tool, result):
    return metrics.registry.get_sample_value(
        "anki_mcp_tool_call_duration_seconds_count", {"tool": tool, "result": result}
    )


def test_tool_calls_are_counted_by_result(metrics, make_store):
    server = build_server(make_store(), metrics)
    asyncio.run(server.call_tool("list_decks", {}))
    with pytest.raises(ToolError):
        asyncio.run(server.call_tool("search_notes", {"query": "deck:("}))
    assert calls(metrics, "list_decks", "ok") == 1
    assert calls(metrics, "search_notes", "error") == 1


def test_tool_calls_over_http_are_counted(metrics, make_store):
    """An SDK update could stop routing requests through call_tool, which the metrics rely on."""
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-11-25",
    }
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_decks", "arguments": {}}}
    with TestClient(build_app(make_store(), TOKEN, metrics)) as client:
        assert client.post("/mcp", json=request, headers=headers).status_code == 200
    assert calls(metrics, "list_decks", "ok") == 1


def test_an_unknown_tool_name_is_not_a_label(metrics, make_store):
    with pytest.raises(ToolError):
        asyncio.run(build_server(make_store(), metrics).call_tool("made_up", {}))
    assert calls(metrics, "unknown", "error") == 1
    assert calls(metrics, "made_up", "error") is None


def failing(metrics):
    """The dashboard's test: the last failure is newer than the last success."""
    value = metrics.registry.get_sample_value
    return value("anki_mcp_last_sync_failure_timestamp_seconds") > value("anki_mcp_last_sync_success_timestamp_seconds")


def refuse(col):
    raise SyncFailed("no")


def test_sync_state_follows_the_latest_sync(metrics, make_store):
    assert not failing(metrics)
    with pytest.raises(SyncFailed), make_store(sync=refuse).synced():
        pass
    assert failing(metrics)
    with make_store().synced():
        pass
    assert not failing(metrics)
    for result in ("ok", "error"):
        assert metrics.registry.get_sample_value("anki_mcp_syncs_total", {"result": result}) == 1


def test_a_failed_push_counts_as_a_failed_sync(metrics, make_store):
    with pytest.raises(SyncFailed), make_store(push=refuse).changing() as col:
        time.sleep(0.002)
        col.decks.id("Spanish")
    assert failing(metrics)


def test_metrics_hold_nothing_from_the_collection(metrics, make_store):
    server = build_server(make_store(), metrics)
    asyncio.run(server.call_tool("create_deck", {"name": "SecretDeck"}))
    with pytest.raises(ToolError):
        asyncio.run(server.call_tool("search_notes", {"query": "SecretWord("}))
    response = TestClient(build_monitoring_app(metrics, 1)).get("/metrics")
    assert response.headers["content-type"].startswith("text/plain")
    assert 'tool="create_deck"' in response.text
    assert "Secret" not in response.text
