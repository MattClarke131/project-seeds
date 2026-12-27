from typing import Annotated

from anki.collection import Collection, StripHtmlMode
from anki.errors import NotFoundError
from anki.notes import Note as AnkiNote
from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from anki_mcp.collection import AnkiStore
from anki_mcp.tools.common import READ_ONLY, reading

PREVIEW_CHARS = 120
NoteIds = Annotated[list[int], Field(min_length=1, max_length=100, description="Note IDs, at most 100")]


class NoteSummary(BaseModel):
    id: int
    note_type: str
    preview: str = Field(description="The sort field, then the other fields, as plain text and shortened")
    tags: list[str]


class SearchResult(BaseModel):
    total: int = Field(description="Every matching note, including those outside this page")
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
    missing_ids: list[int] = Field(description="Requested IDs that match no note")


def plain_text(col: Collection, html: str) -> str:
    # anki.utils.strip_html needs the desktop app's global backend, so use the collection's.
    return col._backend.strip_html(text=html, mode=StripHtmlMode.PRESERVE_MEDIA_FILENAMES).strip()


def summary(col: Collection, note: AnkiNote) -> NoteSummary:
    note_type = note.note_type()
    # The sort field alone can be just a number or an image's filename.
    others = list(note.fields)
    sort_field = others.pop(note_type["sortf"])
    texts = [" ".join(plain_text(col, html).split()) for html in (sort_field, *others)]
    preview = " | ".join(text for text in texts if text)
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
        offset: Annotated[int, Field(ge=0, description="Matches to skip. Add the limit to it for the next page.")] = 0,
    ) -> SearchResult:
        """Search notes with Anki's search syntax, such as `deck:Spanish tag:verb`. Returns a short summary of each, oldest first."""
        with reading(store) as col:
            # Anki promises no order, and pages need a stable one.
            ids = sorted(col.find_notes(query))
            notes = [summary(col, col.get_note(note_id)) for note_id in ids[offset : offset + limit]]
        return SearchResult(total=len(ids), notes=notes)

    @mcp.tool(annotations=READ_ONLY)
    def get_notes(ids: NoteIds) -> NoteList:
        """Read notes in full: every field, tags, note type and decks. IDs that match no note are listed in missing_ids."""
        with reading(store) as col:
            notes, missing_ids = [], []
            for note_id in ids:
                try:
                    notes.append(detail(col, col.get_note(note_id)))
                except NotFoundError:
                    missing_ids.append(note_id)
            return NoteList(notes=notes, missing_ids=missing_ids)
