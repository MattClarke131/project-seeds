from typing import Annotated

from anki.collection import Collection
from anki.decks import DEFAULT_DECK_ID, DeckDict
from anki.utils import ids2str
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import AfterValidator, BaseModel, Field

from anki_mcp.collection import AnkiStore
from anki_mcp.tools.common import ADDS, CHANGES, READ_ONLY, changing, reading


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
DeckId = Annotated[int, Field(description="Deck ID, from list_decks")]


class Deck(BaseModel):
    id: int = Field(description="Anki's deck ID")
    name: str = Field(description="Full deck name. Subdecks join levels with ::")


class DeckList(BaseModel):
    decks: list[Deck]


class CreatedDeck(Deck):
    created: bool = Field(description="False if the deck already existed")


class DeletedDecks(BaseModel):
    decks: list[str] = Field(description="The deleted deck and its subdecks")
    deleted_cards: int


def get_deck(col: Collection, deck_id: int) -> DeckDict:
    deck = col.decks.get(deck_id, default=False)
    if deck is None:
        raise ToolError(f"No deck with ID {deck_id}. Use list_decks to find it.")
    return deck


def count_home_cards(col: Collection, deck_ids: list[int]) -> int:
    """Count the cards that belong to these decks, wherever they are now. A filtered deck only borrows cards."""
    # odid is the home deck of a card in a filtered deck, and 0 for any other card.
    return col.db.scalar(f"select count() from cards where iif(odid, odid, did) in {ids2str(deck_ids)}")


def check_holds_notes(col: Collection, deck_id: int) -> None:
    """Anki itself accepts a missing or filtered deck here, and leaves cards where no one sees them."""
    deck = get_deck(col, deck_id)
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

    @mcp.tool(annotations=CHANGES)
    def rename_deck(deck_id: DeckId, name: DeckName) -> Deck:
        """Rename a deck, or move it under another by changing the levels before its name. Subdecks move with it."""
        with changing(store) as col:
            get_deck(col, deck_id)
            # Anki would add a + to the name instead of refusing.
            if col.decks.id_for_name(name) not in (None, deck_id):
                raise ToolError(f"A deck named {name} already exists.")
            col.decks.rename(deck_id, name)
            return Deck(id=deck_id, name=col.decks.name(deck_id))

    @mcp.tool(annotations=CHANGES)
    def delete_deck(
        deck_id: DeckId,
        delete_cards: Annotated[
            bool, Field(description="Must be true to delete a deck that has cards, in it or its subdecks")
        ] = False,
    ) -> DeletedDecks:
        """Delete a deck and its subdecks, with their cards. Notes left without cards are deleted too."""
        with changing(store) as col:
            deck = get_deck(col, deck_id)
            if deck_id == DEFAULT_DECK_ID:
                raise ToolError("Anki always keeps the Default deck. Delete its notes instead.")
            ids = col.decks.deck_and_child_ids(deck_id)
            cards = count_home_cards(col, ids)
            if cards and not delete_cards:
                raise ToolError(f"{deck['name']} and its subdecks have {cards} card(s). Set delete_cards to delete them too.")
            names = [col.decks.name(id) for id in ids]
            before = col.card_count()
            col.decks.remove([deck_id])
            return DeletedDecks(decks=sorted(names), deleted_cards=before - col.card_count())
