from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from anki_mcp.collection import AnkiStore
from anki_mcp.tools.common import READ_ONLY, reading


class Deck(BaseModel):
    id: int = Field(description="Anki's deck ID")
    name: str = Field(description="Full deck name. Subdecks join levels with ::")


class DeckList(BaseModel):
    decks: list[Deck]


def register(mcp: MCPServer, store: AnkiStore) -> None:
    @mcp.tool(annotations=READ_ONLY)
    def list_decks() -> DeckList:
        """List every deck, after syncing with the Anki sync server."""
        with reading(store) as col:
            decks = col.decks.all_names_and_ids(skip_empty_default=True)
        return DeckList(decks=[Deck(id=d.id, name=d.name) for d in decks])
