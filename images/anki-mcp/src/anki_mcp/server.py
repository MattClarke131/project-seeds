"""The MCP server: its tools and the HTTP entry point."""

import logging
import time
from typing import Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.applications import Starlette

from anki_mcp.auth import RequireToken
from anki_mcp.collection import AnkiStore, SyncClient
from anki_mcp.config import Settings, read_mcp_token
from anki_mcp.metrics import Metrics
from anki_mcp.monitoring import start_monitoring
from anki_mcp.redact import RedactingFormatter
from anki_mcp.tools import decks, note_types, notes, tags

TOOL_MODULES = (decks, notes, note_types, tags)


class MeteredServer(MCPServer):
    """Records the result and duration of every tool call."""

    def __init__(self, metrics: Metrics, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._metrics = metrics

    async def call_tool(self, name: str, *args: Any, **kwargs: Any) -> Any:
        start, result = time.monotonic(), "error"
        try:
            output = await super().call_tool(name, *args, **kwargs)
            result = "ok"
            return output
        finally:
            # Callers choose the name, so an unknown one must not create a new series.
            known = name in {tool.name for tool in await self.list_tools()}
            self._metrics.tool_calls.labels(name if known else "unknown", result).observe(time.monotonic() - start)


def build_server(store: AnkiStore, metrics: Metrics | None = None) -> MCPServer:
    mcp = MeteredServer(
        metrics or Metrics(),
        name="anki",
        instructions=(
            "Works on an Anki collection. Each tool syncs with the sync server first. "
            "A tool that changes something syncs again before it returns, so the change is saved."
        ),
    )
    for module in TOOL_MODULES:
        module.register(mcp, store)

    return mcp


def build_app(store: AnkiStore, token: str, metrics: Metrics | None = None) -> Starlette:
    # Binding beyond localhost turns off the SDK's Host header check; the token stops rebinding attacks instead.
    app = build_server(store, metrics).streamable_http_app(stateless_http=True, host="0.0.0.0")
    app.add_middleware(RequireToken, token=token)
    return app


def main() -> None:
    settings = Settings.from_env()
    token = read_mcp_token()
    logging.basicConfig(level=logging.INFO)
    for handler in logging.getLogger().handlers:
        handler.setFormatter(RedactingFormatter(settings.sync_key, token))
    client = SyncClient(settings.endpoint, settings.sync_key)
    metrics = Metrics()
    store = AnkiStore(
        settings.collection_dir / "collection.anki2", metrics.count_syncs(client.sync), metrics.count_syncs(client.push)
    )
    start_monitoring(metrics, settings.metrics_port, settings.port)
    # log_config=None sends uvicorn's logs through the root handler, so the masking formatter covers them.
    uvicorn.run(build_app(store, token, metrics), host="0.0.0.0", port=settings.port, log_config=None)
