from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel

from anki_mcp.collection import AnkiStore
from anki_mcp.tools.common import READ_ONLY, reading


class NoteTypeSummary(BaseModel):
    id: int
    name: str
    fields: list[str]
    templates: list[str]
    note_count: int


class NoteTypeList(BaseModel):
    note_types: list[NoteTypeSummary]


def register(mcp: MCPServer, store: AnkiStore) -> None:
    @mcp.tool(annotations=READ_ONLY)
    def list_note_types() -> NoteTypeList:
        """List note types with their field and card template names, and how many notes use each."""
        with reading(store) as col:
            note_types = []
            for entry in col.models.all_use_counts():
                note_type = col.models.get(entry.id)
                note_types.append(
                    NoteTypeSummary(
                        id=entry.id,
                        name=entry.name,
                        fields=[f["name"] for f in note_type["flds"]],
                        templates=[t["name"] for t in note_type["tmpls"]],
                        note_count=entry.use_count,
                    )
                )
        return NoteTypeList(note_types=note_types)
