from typing import Annotated

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from anki_mcp.collection import AnkiStore
from anki_mcp.tools.common import ADDS, CHANGES, READ_ONLY, Tag, changing, reading
from anki_mcp.tools.notes import NoteIds, get_note

Tags = Annotated[list[Tag], Field(min_length=1, max_length=50)]


class TagList(BaseModel):
    tags: list[str] = Field(description="Every tag in the collection. Child tags join levels with ::")


class TagChange(BaseModel):
    changed_notes: int = Field(description="Notes whose tags changed")


def register(mcp: MCPServer, store: AnkiStore) -> None:
    @mcp.tool(annotations=READ_ONLY)
    def list_tags() -> TagList:
        """List every tag in the collection. Anki keeps unused tags, so some may match no notes."""
        with reading(store) as col:
            return TagList(tags=sorted(col.tags.all(), key=str.lower))

    @mcp.tool(annotations=ADDS)
    def add_tags(note_ids: NoteIds, tags: Tags) -> TagChange:
        """Add tags to notes. Keeps the tags they have."""
        with changing(store) as col:
            for note_id in note_ids:
                get_note(col, note_id)
            return TagChange(changed_notes=col.tags.bulk_add(note_ids, " ".join(tags)).count)

    @mcp.tool(annotations=CHANGES)
    def remove_tags(note_ids: NoteIds, tags: Tags) -> TagChange:
        """Remove tags from notes, with their child tags: removing verb also removes verb::irregular."""
        with changing(store) as col:
            for note_id in note_ids:
                get_note(col, note_id)
            return TagChange(changed_notes=col.tags.bulk_remove(note_ids, " ".join(tags)).count)
