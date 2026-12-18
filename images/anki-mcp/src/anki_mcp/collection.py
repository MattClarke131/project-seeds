"""The server's local copy of the collection, and syncing it with the sync server."""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from enum import Enum
from pathlib import Path

from anki.collection import Collection
from anki.errors import NetworkError, SyncError, SyncErrorKind
from anki.sync import SyncAuth
from anki.sync_pb2 import SyncCollectionResponse

from anki_mcp.redact import redact

Required = SyncCollectionResponse.ChangesRequired


class SyncFailed(Exception):
    """A sync problem, with a message safe to show the client."""


class FullSync(Enum):
    NOT_NEEDED = "not needed"
    DOWNLOAD = "download"


def full_sync_choice(required: Required.ValueType) -> FullSync:
    """Decide how to finish a sync. This server never uploads a whole collection."""
    if required in (Required.NO_CHANGES, Required.NORMAL_SYNC):
        return FullSync.NOT_NEEDED
    # On a conflict the server's copy wins: the local copy is only a cache so far.
    if required in (Required.FULL_DOWNLOAD, Required.FULL_SYNC):
        return FullSync.DOWNLOAD
    if required == Required.FULL_UPLOAD:
        raise SyncFailed(
            "The sync server's collection has no cards. This server never uploads a whole collection, so it stopped."
        )
    raise SyncFailed(f"Unknown sync result: {required}")


class SyncClient:
    """Syncs with the session key the sync server derives for the account, so no password is held here."""

    def __init__(self, endpoint: str, sync_key: str) -> None:
        self._endpoint = endpoint
        self._key = sync_key

    def sync(self, col: Collection) -> None:
        auth = SyncAuth(hkey=self._key, endpoint=self._endpoint)
        try:
            out = col.sync_collection(auth, sync_media=False)
            if full_sync_choice(out.required) is FullSync.DOWNLOAD:
                col.close_for_full_sync()
                try:
                    # server_usn is the media sync number; leaving it unset skips media sync.
                    col.full_upload_or_download(auth=auth, server_usn=None, upload=False)
                finally:
                    col.reopen(after_full_sync=True)
        except SyncError as e:
            if e.kind is SyncErrorKind.AUTH:
                raise SyncFailed("The sync server rejected the key in ANKI_SYNC_HKEY.") from e
            raise SyncFailed(f"Sync failed: {self._clean(e)}") from e
        except NetworkError as e:
            raise SyncFailed(f"Could not reach the sync server at {self._endpoint}: {self._clean(e)}") from e

    def _clean(self, error: Exception) -> str:
        # The library's own error text is returned to the client, so mask the key in it.
        return redact(str(error), self._key)


class AnkiStore:
    """One collection, synced before each use. Tools run in worker threads, so a lock serializes them."""

    def __init__(self, path: Path, sync: Callable[[Collection], None]) -> None:
        self._path = path
        self._sync = sync
        self._lock = threading.Lock()
        self._col: Collection | None = None

    @contextmanager
    def synced(self) -> Iterator[Collection]:
        with self._lock:
            if self._col is None:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._col = Collection(str(self._path))
            try:
                self._sync(self._col)
            except SyncFailed:
                raise
            except BaseException:
                # A full download that can't reopen the collection leaves it unusable, so open it again next time.
                col, self._col = self._col, None
                with suppress(Exception):
                    col.close()
                raise
            yield self._col

    def close(self) -> None:
        with self._lock:
            if self._col is not None:
                self._col.close()
                self._col = None
