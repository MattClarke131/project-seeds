"""The MCP server: its tools, a health check and the HTTP entry point."""

import logging

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from anki_mcp.collection import AnkiStore, SyncClient, SyncFailed
from anki_mcp.config import Settings
from anki_mcp.redact import RedactingFormatter

READ_ONLY = ToolAnnotations(read_only_hint=True)


class Deck(BaseModel):
    id: int = Field(description="Anki's deck ID")
    name: str = Field(description="Full deck name. Subdecks join levels with ::")


class DeckList(BaseModel):
    decks: list[Deck]


def build_server(store: AnkiStore) -> MCPServer:
    mcp = MCPServer(
        name="anki",
        instructions="Reads an Anki collection. Each tool syncs with the sync server first.",
    )

    @mcp.tool(annotations=READ_ONLY)
    def list_decks() -> DeckList:
        """List every deck, after syncing with the Anki sync server."""
        try:
            with store.synced() as col:
                decks = col.decks.all_names_and_ids(skip_empty_default=True)
        except SyncFailed as e:
            raise ToolError(str(e)) from e
        return DeckList(decks=[Deck(id=d.id, name=d.name) for d in decks])

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> PlainTextResponse:
        return PlainTextResponse("ok")

    return mcp


def main() -> None:
    settings = Settings.from_env()
    logging.basicConfig(level=logging.INFO)
    for handler in logging.getLogger().handlers:
        handler.setFormatter(RedactingFormatter(settings.sync_key))
    sync = SyncClient(settings.endpoint, settings.sync_key).sync
    store = AnkiStore(settings.collection_dir / "collection.anki2", sync)
    # Binding beyond localhost turns off the SDK's Host header check; the network policy limits callers instead.
    app = build_server(store).streamable_http_app(stateless_http=True, host="0.0.0.0")
    # log_config=None sends uvicorn's logs through the root handler, so the masking formatter covers them.
    uvicorn.run(app, host="0.0.0.0", port=settings.port, log_config=None)
