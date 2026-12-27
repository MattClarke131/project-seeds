"""Helpers shared by the tool modules."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from anki.collection import Collection
from anki.errors import FilteredDeckError, InvalidInput, NotFoundError, SearchError
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from anki_mcp.collection import AnkiStore, SyncFailed

READ_ONLY = ToolAnnotations(read_only_hint=True)
ADDS = ToolAnnotations(read_only_hint=False, destructive_hint=False)
# Overwrites or removes something. Clients can ask the user first.
CHANGES = ToolAnnotations(read_only_hint=False, destructive_hint=True)

# Anki errors caused by the caller's input, shown to the client as they are.
INPUT_ERRORS = (FilteredDeckError, InvalidInput, NotFoundError, SearchError)

# Anki separates tags with spaces, so a space would split one tag in two.
Tag = Annotated[str, Field(pattern=r"^\S+$", max_length=100, description="A tag without spaces. Child tags join levels with ::")]


@contextmanager
def tool_errors() -> Iterator[None]:
    """Turn sync and input problems into tool errors."""
    try:
        yield
    except (SyncFailed, *INPUT_ERRORS) as e:
        raise ToolError(str(e)) from e


@contextmanager
def reading(store: AnkiStore) -> Iterator[Collection]:
    """A freshly synced collection, for reading."""
    with tool_errors(), store.synced() as col:
        yield col


@contextmanager
def changing(store: AnkiStore) -> Iterator[Collection]:
    """A freshly synced collection to change. The change is synced before this returns, or dropped."""
    with tool_errors(), store.changing() as col:
        yield col
