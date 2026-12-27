import unicodedata
from typing import Annotated

from anki.collection import AddNoteRequest, Collection, StripHtmlMode
from anki.errors import NotFoundError
from anki.notes import Note as AnkiNote
from anki.notes import NoteFieldsCheckResult
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from anki_mcp.collection import AnkiStore
from anki_mcp.tools.common import ADDS, CHANGES, READ_ONLY, Tag, changing, reading
from anki_mcp.tools.decks import check_holds_notes

PREVIEW_CHARS = 120


def without_repeats(ids: list[int]) -> list[int]:
    # Anki's tag functions fail on a repeated ID.
    return list(dict.fromkeys(ids))


NoteIds = Annotated[
    list[int],
    Field(min_length=1, max_length=100, description="Note IDs, at most 100"),
    AfterValidator(without_repeats),
]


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


class NewNote(BaseModel):
    # Reject a misspelled or misplaced key instead of dropping it.
    model_config = ConfigDict(extra="forbid")

    note_type: str = Field(description="Note type name, from list_note_types")
    fields: dict[str, str] = Field(description="Field name to HTML content, so write < as &lt;. Fields left out stay empty.")
    tags: list[Tag] = []


class AddedNotes(BaseModel):
    ids: list[int] = Field(description="New note IDs, in the order given")
    card_count: int = Field(description="Cards created. A note can make several.")


class DeletedNotes(BaseModel):
    notes: list[NoteSummary]
    deleted_cards: int


def get_note(col: Collection, note_id: int) -> AnkiNote:
    try:
        return col.get_note(note_id)
    except NotFoundError:
        raise ToolError(f"No note with ID {note_id}.") from None


def plain_text(col: Collection, html: str) -> str:
    # anki.utils.strip_html needs the desktop app's global backend, so use the collection's.
    return col._backend.strip_html(text=html, mode=StripHtmlMode.PRESERVE_MEDIA_FILENAMES).strip()


def set_fields(note: AnkiNote, fields: dict[str, str]) -> None:
    unknown = [name for name in fields if name not in note]
    if unknown:
        raise ToolError(f"{note.note_type()['name']} has no field {', '.join(unknown)}. Its fields: {', '.join(note.keys())}.")
    for name, html in fields.items():
        note[name] = html


def is_duplicate(col: Collection, note: AnkiNote) -> bool:
    # Anki reports one problem per note, so a cloze problem in another field would hide a duplicate.
    first_only = col.new_note(note.note_type())
    first_only.id = note.id
    first_only.fields[0] = note.fields[0]
    return first_only.fields_check() == NoteFieldsCheckResult.DUPLICATE


def check_content(
    col: Collection,
    note: AnkiNote,
    allow_duplicates: bool,
    known: NoteFieldsCheckResult.ValueType = NoteFieldsCheckResult.NORMAL,
) -> None:
    """Refuse what Anki's own editor warns about, except a problem the note is known to have already."""
    note_type, first_field = note.note_type()["name"], note.keys()[0]
    if not allow_duplicates and is_duplicate(col, note):
        raise ToolError(f"Another {note_type} note has the same {first_field}. Set allow_duplicates to allow it.")
    state = note.fields_check()
    problem = {
        NoteFieldsCheckResult.EMPTY: f"{first_field} is empty.",
        NoteFieldsCheckResult.MISSING_CLOZE: f"{note_type} needs a cloze deletion, such as {{{{c1::Paris}}}}.",
        NoteFieldsCheckResult.NOTETYPE_NOT_CLOZE: f"It has a cloze deletion, but {note_type} is not a cloze note type.",
        NoteFieldsCheckResult.FIELD_NOT_CLOZE: "It has a cloze deletion in a field that doesn't support one.",
    }.get(state)
    if problem and state != known:
        raise ToolError(problem)


def build_notes(col: Collection, new_notes: list[NewNote], allow_duplicates: bool) -> list[AnkiNote]:
    """Check every note before any is added, and report all the problems at once."""
    notes, problems, seen = [], [], set()
    for position, new in enumerate(new_notes, start=1):
        try:
            note_type = col.models.by_name(new.note_type)
            if note_type is None:
                raise ToolError(f"No note type named {new.note_type}. Use list_note_types to find it.")
            note = col.new_note(note_type)
            set_fields(note, new.fields)
            note.tags = new.tags
            check_content(col, note, allow_duplicates)
            # Anki compares only with notes already in the collection, and stores text as NFC.
            key = (note_type["id"], unicodedata.normalize("NFC", plain_text(col, note.fields[0])))
            if key in seen and not allow_duplicates:
                raise ToolError("It repeats an earlier note in this call.")
            seen.add(key)
            notes.append(note)
        except ToolError as e:
            problems.append(f"Note {position}: {e}")
    if problems:
        raise ToolError("\n".join(["No notes were added.", *problems]))
    return notes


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

    @mcp.tool(annotations=ADDS)
    def add_notes(
        deck_id: Annotated[int, Field(description="Deck for the new cards, from list_decks or create_deck")],
        notes: Annotated[list[NewNote], Field(min_length=1, max_length=100)],
        allow_duplicates: Annotated[
            bool, Field(description="Add notes whose first field matches another note of the same type")
        ] = False,
    ) -> AddedNotes:
        """Add up to 100 notes to one deck. If any note has a problem, none are added."""
        with changing(store) as col:
            check_holds_notes(col, deck_id)
            added = build_notes(col, notes, allow_duplicates)
            col.add_notes([AddNoteRequest(note, deck_id) for note in added])
            return AddedNotes(ids=[note.id for note in added], card_count=sum(len(note.card_ids()) for note in added))

    @mcp.tool(annotations=CHANGES)
    def update_note(
        id: Annotated[int, Field(description="Note ID")],
        fields: Annotated[
            dict[str, str],
            Field(min_length=1, description="Field name to new HTML content, so write < as &lt;. Fields left out stay as they are."),
        ],
        allow_duplicates: Annotated[
            bool, Field(description="Allow a first field that matches another note of the same type")
        ] = False,
    ) -> Note:
        """Replace the content of some of a note's fields. Keeps its tags, cards and scheduling. Returns the whole note."""
        with changing(store) as col:
            note = get_note(col, id)
            first_field, known = note.fields[0], note.fields_check()
            set_fields(note, fields)
            # A problem the note already had must not block an edit to its other fields.
            check_content(col, note, allow_duplicates or note.fields[0] == first_field, known)
            col.update_note(note)
            return detail(col, get_note(col, id))

    @mcp.tool(annotations=CHANGES)
    def delete_notes(ids: NoteIds) -> DeletedNotes:
        """Delete notes with all their cards and review history. If any ID is missing, none are deleted."""
        with changing(store) as col:
            notes = [get_note(col, note_id) for note_id in ids]
            deleted = DeletedNotes(
                notes=[summary(col, note) for note in notes],
                deleted_cards=sum(len(note.card_ids()) for note in notes),
            )
            col.remove_notes([note.id for note in notes])
            return deleted
