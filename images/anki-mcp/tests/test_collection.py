import pytest

from anki_mcp.collection import AnkiStore, FullSync, Required, SyncFailed, full_sync_choice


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
