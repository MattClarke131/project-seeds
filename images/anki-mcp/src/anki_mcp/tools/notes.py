from typing import Annotated

from anki.collection import Collection, StripHtmlMode
from anki.errors import NotFoundError
from anki.notes import Note as AnkiNote
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from anki_mcp.collection import AnkiStore
from anki_mcp.tools.common import READ_ONLY, reading

PREVIEW_CHARS = 120
NoteIds = Annotated[list[int], Field(min_length=1, max_length=100, description="Note IDs, at most 100")]


class NoteSummary(BaseModel):
    id: int
    note_type: str
    preview: str = Field(description="The sort field as plain text, shortened")
    tags: list[str]


class SearchResult(BaseModel):
    total: int = Field(description="Every matching note, including those past the limit")
    notes: list[NoteSummary]


class Note(BaseModel):
    id: int
    note_type: str
    fields: dict[str, str] = Field(description="Field name to HTML content, in the note type's order")
    tags: list[str]
    decks: list[str] = Field(description="Decks holding this note's cards")
    card_ids: list[int]


class NoteList(BaseModel):
    notes: list[Note]


def get_note(col: Collection, note_id: int) -> AnkiNote:
    try:
        return col.get_note(note_id)
    except NotFoundError:
        raise ToolError(f"No note with ID {note_id}.") from None


def summary(col: Collection, note: AnkiNote) -> NoteSummary:
    note_type = note.note_type()
    # anki.utils.strip_html needs the desktop app's global backend, so use the collection's.
    sort_field = note.fields[note_type["sortf"]]
    preview = col._backend.strip_html(text=sort_field, mode=StripHtmlMode.PRESERVE_MEDIA_FILENAMES).strip()
    if len(preview) > PREVIEW_CHARS:
        preview = preview[: PREVIEW_CHARS - 1] + "…"
    return NoteSummary(id=note.id, note_type=note_type["name"], preview=preview, tags=note.tags)


def detail(col: Collection, note: AnkiNote) -> Note:
    cards = note.cards()
    decks = sorted({col.decks.name(card.did) for card in cards})
    return Note(
        id=note.id,
        note_type=note.note_type()["name"],
        fields=dict(note.items()),
        tags=note.tags,
        decks=decks,
        card_ids=[card.id for card in cards],
    )


def register(mcp: MCPServer, store: AnkiStore) -> None:
    @mcp.tool(annotations=READ_ONLY)
    def search_notes(
        query: Annotated[str, Field(max_length=1000, description="Anki search syntax, as in the desktop browser. Empty matches every note.")],
        limit: Annotated[int, Field(ge=1, le=200)] = 50,
    ) -> SearchResult:
        """Search notes with Anki's search syntax, such as `deck:Spanish tag:verb`. Returns a short summary of each."""
        with reading(store) as col:
            ids = col.find_notes(query)
            notes = [summary(col, col.get_note(note_id)) for note_id in ids[:limit]]
        return SearchResult(total=len(ids), notes=notes)

    @mcp.tool(annotations=READ_ONLY)
    def get_notes(ids: NoteIds) -> NoteList:
        """Read notes in full: every field, tags, note type and decks."""
        with reading(store) as col:
            return NoteList(notes=[detail(col, get_note(col, note_id)) for note_id in ids])
