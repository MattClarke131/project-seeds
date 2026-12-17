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
