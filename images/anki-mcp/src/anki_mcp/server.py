"""The MCP server: its tools, a health check and the HTTP entry point."""

import logging

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from anki_mcp.auth import RequireToken
from anki_mcp.collection import AnkiStore, SyncClient
from anki_mcp.config import Settings, read_mcp_token
from anki_mcp.redact import RedactingFormatter
from anki_mcp.tools import decks, note_types, notes, tags

TOOL_MODULES = (decks, notes, note_types, tags)


def build_server(store: AnkiStore) -> MCPServer:
    mcp = MCPServer(
        name="anki",
        instructions=(
            "Works on an Anki collection. Each tool syncs with the sync server first. "
            "A tool that changes something syncs again before it returns, so the change is saved."
        ),
    )
    for module in TOOL_MODULES:
        module.register(mcp, store)

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> PlainTextResponse:
        return PlainTextResponse("ok")

    return mcp


def build_app(store: AnkiStore, token: str) -> Starlette:
    # Binding beyond localhost turns off the SDK's Host header check; the token stops rebinding attacks instead.
    app = build_server(store).streamable_http_app(stateless_http=True, host="0.0.0.0")
    app.add_middleware(RequireToken, token=token)
    return app


def main() -> None:
    settings = Settings.from_env()
    token = read_mcp_token()
    logging.basicConfig(level=logging.INFO)
    for handler in logging.getLogger().handlers:
        handler.setFormatter(RedactingFormatter(settings.sync_key, token))
    client = SyncClient(settings.endpoint, settings.sync_key)
    store = AnkiStore(settings.collection_dir / "collection.anki2", client.sync, client.push)
    # log_config=None sends uvicorn's logs through the root handler, so the masking formatter covers them.
    uvicorn.run(build_app(store, token), host="0.0.0.0", port=settings.port, log_config=None)
