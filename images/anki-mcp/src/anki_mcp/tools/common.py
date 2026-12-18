"""Helpers shared by the tool modules."""

from collections.abc import Iterator
from contextlib import contextmanager

from anki.collection import Collection
from anki.errors import InvalidInput, NotFoundError, SearchError
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from anki_mcp.collection import AnkiStore, SyncFailed

READ_ONLY = ToolAnnotations(read_only_hint=True)

# Anki errors caused by the caller's input, shown to the client as they are.
INPUT_ERRORS = (InvalidInput, NotFoundError, SearchError)


@contextmanager
def reading(store: AnkiStore) -> Iterator[Collection]:
    """A freshly synced collection, with sync and input problems turned into tool errors."""
    try:
        with store.synced() as col:
            yield col
    except SyncFailed as e:
        raise ToolError(str(e)) from e
    except INPUT_ERRORS as e:
        raise ToolError(str(e)) from e
