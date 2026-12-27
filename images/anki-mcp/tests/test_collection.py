import hashlib

import pytest
from anki.collection import Collection
from anki.errors import NetworkError, SyncError, SyncErrorKind

from anki_mcp.collection import AnkiStore, FullSync, Required, SyncClient, SyncFailed, full_sync_choice


def no_sync(col):
    pass


@pytest.mark.parametrize(
    ("required", "choice"),
    [
        (Required.NO_CHANGES, FullSync.NOT_NEEDED),
        (Required.NORMAL_SYNC, FullSync.NOT_NEEDED),
        (Required.FULL_DOWNLOAD, FullSync.DOWNLOAD),
        (Required.FULL_SYNC, FullSync.DOWNLOAD),
    ],
)
def test_full_sync_choice(required, choice):
    assert full_sync_choice(required) is choice


def test_full_sync_never_uploads():
    with pytest.raises(SyncFailed, match="never uploads"):
        full_sync_choice(Required.FULL_UPLOAD)


def test_store_syncs_before_each_use(tmp_path):
    calls = []
    store = AnkiStore(tmp_path / "collection.anki2", calls.append, no_sync)
    try:
        with store.synced():
            pass
        with store.synced():
            pass
    finally:
        store.close()
    assert len(calls) == 2


def test_store_pushes_only_when_something_changed(tmp_path):
    pushes = []
    store = AnkiStore(tmp_path / "collection.anki2", no_sync, pushes.append)
    try:
        with store.changing():
            pass
        assert pushes == []
        with store.changing() as col:
            col.decks.id("Spanish")
        assert len(pushes) == 1
    finally:
        store.close()


def test_store_drops_a_change_that_did_not_sync(tmp_path):
    def fail(col):
        raise SyncFailed("Could not reach the sync server.")

    store = AnkiStore(tmp_path / "collection.anki2", no_sync, fail)
    try:
        with pytest.raises(SyncFailed, match="Check before trying again"):
            with store.changing() as col:
                col.decks.id("Spanish")
        with store.synced() as col:
            assert col.decks.id_for_name("Spanish") is None
    finally:
        store.close()


def test_store_drops_a_half_finished_change(tmp_path):
    pushes = []
    store = AnkiStore(tmp_path / "collection.anki2", no_sync, pushes.append)
    try:
        with pytest.raises(RuntimeError):
            with store.changing() as col:
                col.decks.id("Spanish")
                raise RuntimeError
        with store.synced() as col:
            assert col.decks.id_for_name("Spanish") is None
        assert pushes == []
    finally:
        store.close()


def test_store_recovers_if_the_collection_breaks_during_a_change(tmp_path):
    store = AnkiStore(tmp_path / "collection.anki2", no_sync, no_sync)
    try:
        with pytest.raises(RuntimeError, match="original"), store.changing() as col:
            col.decks.id("Spanish")
            col.close()
            raise RuntimeError("original")
        with store.synced() as col:
            assert col.decks.id_for_name("Spanish") is None
    finally:
        store.close()


def test_store_keeps_the_first_error_if_closing_fails(tmp_path, monkeypatch):
    store = AnkiStore(tmp_path / "collection.anki2", no_sync, no_sync)
    try:
        with pytest.raises(RuntimeError, match="original"), store.changing() as col:
            col.decks.id("Spanish")
            close = col.close

            def close_then_fail():
                close()
                raise OSError("close failed")

            monkeypatch.setattr(col, "close", close_then_fail)
            raise RuntimeError("original")
        with store.synced() as col:
            assert col.decks.id_for_name("Spanish") is None
    finally:
        store.close()


def test_store_ignores_a_copy_left_by_a_crash(tmp_path):
    path = tmp_path / "collection.anki2"
    leftover = Collection(str(path))
    leftover.decks.id("Spanish")
    leftover.close()

    store = AnkiStore(path, no_sync, no_sync)
    try:
        with store.synced() as col:
            assert col.decks.id_for_name("Spanish") is None
    finally:
        store.close()


def test_store_reopens_after_a_sync_leaves_the_collection_closed(tmp_path):
    calls = []

    def break_first_time(col):
        calls.append(col)
        if len(calls) == 1:
            col.close()
            raise RuntimeError("could not reopen")

    store = AnkiStore(tmp_path / "collection.anki2", break_first_time, no_sync)
    try:
        with pytest.raises(RuntimeError), store.synced():
            pass
        with store.synced() as col:
            assert col.decks.all_names_and_ids()
    finally:
        store.close()


class FakeCollection:
    """Stands in for Collection: only the calls SyncClient makes."""

    def __init__(self, error):
        self.error = error
        self.auth = None

    def sync_collection(self, auth, sync_media):
        self.auth = auth
        raise self.error


# Computed, so no key-shaped literal sits in the file.
KEY = hashlib.sha1(b"collection-test").hexdigest()


def sync_error(message, kind):
    return SyncError(message, None, None, None, kind)


def test_sync_sends_the_key_and_endpoint():
    col = FakeCollection(sync_error("x", SyncErrorKind.OTHER))
    with pytest.raises(SyncFailed):
        SyncClient("http://anki:8080/", KEY).sync(col)
    assert (col.auth.hkey, col.auth.endpoint) == (KEY, "http://anki:8080/")


def test_rejected_key_is_reported_without_showing_it():
    col = FakeCollection(sync_error(f"bad key {KEY}", SyncErrorKind.AUTH))
    with pytest.raises(SyncFailed, match="ANKI_SYNC_HKEY") as error:
        SyncClient("http://anki:8080/", KEY).sync(col)
    assert KEY not in str(error.value)


@pytest.mark.parametrize(
    "error",
    [
        sync_error(f"server said {KEY}", SyncErrorKind.OTHER),
        NetworkError(f"connect failed for {KEY}", None, None, None),
    ],
)
@pytest.mark.parametrize("method", ["sync", "push"])
def test_library_errors_are_masked(error, method):
    with pytest.raises(SyncFailed) as raised:
        getattr(SyncClient("http://anki:8080/", KEY), method)(FakeCollection(error))
    assert KEY not in str(raised.value)
