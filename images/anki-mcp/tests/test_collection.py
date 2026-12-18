import hashlib

import pytest
from anki.errors import NetworkError, SyncError, SyncErrorKind

from anki_mcp.collection import AnkiStore, FullSync, Required, SyncClient, SyncFailed, full_sync_choice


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
    store = AnkiStore(tmp_path / "collection.anki2", calls.append)
    try:
        with store.synced():
            pass
        with store.synced():
            pass
    finally:
        store.close()
    assert len(calls) == 2


def test_store_reopens_after_a_sync_leaves_the_collection_closed(tmp_path):
    calls = []

    def break_first_time(col):
        calls.append(col)
        if len(calls) == 1:
            col.close()
            raise RuntimeError("could not reopen")

    store = AnkiStore(tmp_path / "collection.anki2", break_first_time)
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
def test_library_errors_are_masked(error):
    with pytest.raises(SyncFailed) as raised:
        SyncClient("http://anki:8080/", KEY).sync(FakeCollection(error))
    assert KEY not in str(raised.value)
