from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from anki_mcp.collection import AnkiStore
from anki_mcp.tools.common import READ_ONLY, reading


class TagList(BaseModel):
    tags: list[str] = Field(description="Every tag in the collection. Child tags join levels with ::")


def register(mcp: MCPServer, store: AnkiStore) -> None:
    @mcp.tool(annotations=READ_ONLY)
    def list_tags() -> TagList:
        """List every tag in the collection. Anki keeps unused tags, so some may match no notes."""
        with reading(store) as col:
            return TagList(tags=sorted(col.tags.all(), key=str.lower))
