"""The server's local copy of the collection, and syncing it with the sync server."""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from enum import Enum
from pathlib import Path

from anki.collection import Collection
from anki.errors import NetworkError, SyncError, SyncErrorKind
from anki.sync_pb2 import SyncCollectionResponse

from anki_mcp.config import Login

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
    def __init__(self, endpoint: str, login: Login) -> None:
        self._endpoint = endpoint
        self._login = login
        self._auth = None

    def sync(self, col: Collection) -> None:
        try:
            if self._auth is None:
                self._auth = col.sync_login(self._login.username, self._login.password, self._endpoint)
            out = col.sync_collection(self._auth, sync_media=False)
            if full_sync_choice(out.required) is FullSync.DOWNLOAD:
                col.close_for_full_sync()
                try:
                    # server_usn is the media sync number; leaving it unset skips media sync.
                    col.full_upload_or_download(auth=self._auth, server_usn=None, upload=False)
                finally:
                    col.reopen(after_full_sync=True)
        except SyncError as e:
            if e.kind is SyncErrorKind.AUTH:
                self._auth = None
                raise SyncFailed("The sync server rejected the login in ANKI_SYNC_USER.") from e
            raise SyncFailed(f"Sync failed: {e}") from e
        except NetworkError as e:
            raise SyncFailed(f"Could not reach the sync server at {self._endpoint}: {e}") from e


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
