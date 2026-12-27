"""The server's local copy of the collection, and syncing it with the sync server."""

import threading
import time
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
        self._auth = SyncAuth(hkey=sync_key, endpoint=endpoint)

    def sync(self, col: Collection) -> None:
        """Bring the local copy up to date, downloading it whole if the server requires that."""
        with self._sync_errors():
            if full_sync_choice(self._sync_changes(col)) is FullSync.DOWNLOAD:
                col.close_for_full_sync()
                try:
                    # server_usn is the media sync number; leaving it unset skips media sync.
                    col.full_upload_or_download(auth=self._auth, server_usn=None, upload=False)
                finally:
                    col.reopen(after_full_sync=True)

    def push(self, col: Collection) -> None:
        """Send local changes. Refuses a full sync, since a download would silently drop them."""
        with self._sync_errors():
            if self._sync_changes(col) not in (Required.NO_CHANGES, Required.NORMAL_SYNC):
                raise SyncFailed("The collection on the sync server was replaced in the meantime.")
            # Anki skips a sync, without an error, if another device's change has the same modification time.
            mod, last_sync = col.db.first("select mod, ls from col")
            if mod != last_sync:
                raise SyncFailed("The sync server did not take the change.")

    def download_media(self, col: Collection) -> None:
        """Fetch images and audio. For a new local copy only: media sync also sends local changes."""
        with self._sync_errors():
            col.sync_media(self._auth)
            # Runs in the background. The status call raises if it failed.
            while col.media_sync_status().active:
                time.sleep(0.2)

    def _sync_changes(self, col: Collection) -> Required.ValueType:
        return col.sync_collection(self._auth, sync_media=False).required

    @contextmanager
    def _sync_errors(self) -> Iterator[None]:
        try:
            yield
        except SyncError as e:
            if e.kind is SyncErrorKind.AUTH:
                raise SyncFailed("The sync server rejected the key in ANKI_SYNC_HKEY.") from e
            raise SyncFailed(f"Sync failed: {self._clean(e)}") from e
        except NetworkError as e:
            raise SyncFailed(f"Could not reach the sync server at {self._endpoint}: {self._clean(e)}") from e

    def _clean(self, error: Exception) -> str:
        # The library's own error text is returned to the client, so mask the key in it.
        return redact(str(error), self._key)


def rows_written(col: Collection) -> int:
    """SQLite's count of rows written so far. Unlike col.mod, it can't miss a change made within a millisecond."""
    return col.db.scalar("select total_changes()")


def may_have_changed(col: Collection, writes: int) -> bool:
    """Whether rows were written since `writes`. Assumes so if the collection is too broken to ask."""
    try:
        return rows_written(col) != writes
    except Exception:
        return True


class AnkiStore:
    """One collection, synced before each use. Tools run in worker threads, so a lock serializes them."""

    def __init__(self, path: Path, sync: Callable[[Collection], None], push: Callable[[Collection], None]) -> None:
        self._path = path
        self._sync = sync
        self._push = push
        self._lock = threading.Lock()
        self._col: Collection | None = None

    @contextmanager
    def synced(self) -> Iterator[Collection]:
        """A freshly synced collection, for reading."""
        with self._lock:
            yield self._open_and_sync()

    @contextmanager
    def changing(self) -> Iterator[Collection]:
        """A freshly synced collection to change. The change reaches the sync server, or is dropped here too."""
        with self._lock:
            col = self._open_and_sync()
            synced_mod, writes = col.mod, rows_written(col)
            try:
                yield col
                if rows_written(col) != writes:
                    # Anki skips a sync when both sides have the same modification time, which is in milliseconds.
                    if col.mod == synced_mod:
                        col.db.execute("update col set mod = mod + 1")
                    self._push_change(col)
            except BaseException:
                # Otherwise the next sync would push a change the client was told had failed.
                if may_have_changed(col, writes):
                    self._discard()
                raise

    def close(self) -> None:
        with self._lock:
            if self._col is not None:
                self._col.close()
                self._col = None

    def _open_and_sync(self) -> Collection:
        if self._col is None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            # A copy left by a crash or a failed change may hold changes that the next sync would push.
            for path in self._path.parent.glob(f"{self._path.name}*"):
                path.unlink()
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
        return self._col

    def _push_change(self, col: Collection) -> None:
        try:
            self._push(col)
        except SyncFailed as e:
            # The connection can drop after the server saved the change, so don't claim that nothing changed.
            raise SyncFailed(f"{e} The change was probably not saved. Check before trying again.") from e

    def _discard(self) -> None:
        """Drop the local copy. The next use deletes its files and downloads it again."""
        col, self._col = self._col, None
        with suppress(Exception):
            col.close()
