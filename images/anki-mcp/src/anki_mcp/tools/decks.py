from typing import Annotated

from anki.collection import Collection
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import AfterValidator, BaseModel, Field

from anki_mcp.collection import AnkiStore
from anki_mcp.tools.common import ADDS, READ_ONLY, changing, reading


def no_blank_level(name: str) -> str:
    # Anki would rename a blank level to "blank".
    if not all(level.strip() for level in name.split("::")):
        raise ValueError("every deck level needs a name")
    return name


DeckName = Annotated[
    str,
    Field(max_length=200, description="Full deck name. Join levels with ::, as in Spanish::Verbs"),
    AfterValidator(no_blank_level),
]


class Deck(BaseModel):
    id: int = Field(description="Anki's deck ID")
    name: str = Field(description="Full deck name. Subdecks join levels with ::")


class DeckList(BaseModel):
    decks: list[Deck]


class CreatedDeck(Deck):
    created: bool = Field(description="False if the deck already existed")


def check_holds_notes(col: Collection, deck_id: int) -> None:
    """Anki itself accepts a missing or filtered deck here, and leaves cards where no one sees them."""
    deck = col.decks.get(deck_id, default=False)
    if deck is None:
        raise ToolError(f"No deck with ID {deck_id}. Use list_decks to find it.")
    if deck["dyn"]:
        raise ToolError(f"{deck['name']} is a filtered deck, which can't hold new notes.")


def register(mcp: MCPServer, store: AnkiStore) -> None:
    @mcp.tool(annotations=READ_ONLY)
    def list_decks() -> DeckList:
        """List every deck, after syncing with the Anki sync server."""
        with reading(store) as col:
            decks = col.decks.all_names_and_ids(skip_empty_default=True)
        return DeckList(decks=[Deck(id=d.id, name=d.name) for d in decks])

    @mcp.tool(annotations=ADDS)
    def create_deck(name: DeckName) -> CreatedDeck:
        """Create a deck, along with any missing parent decks. Returns the existing deck if there is one."""
        with changing(store) as col:
            existed = col.decks.id_for_name(name) is not None
            deck_id = col.decks.add_normal_deck_with_name(name).id
            return CreatedDeck(id=deck_id, name=col.decks.name(deck_id), created=not existed)
