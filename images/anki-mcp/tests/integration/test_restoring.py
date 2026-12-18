"""A backup brings back what was deleted, on every device."""

from datetime import UTC, datetime

from anki.collection import Collection

from anki_mcp.backup import back_up, unpack
from anki_mcp.config import derive_sync_key
from anki_mcp.collection import Required, SyncClient


def test_restore_reaches_every_device(phone, mcp, sync_server, tmp_path):
    note_id = phone.add_note("Capitals", "France", "Paris")
    phone.add_note("Capitals", "Spain", "Madrid")
    phone.replace_server_collection()

    backups = tmp_path / "backups"
    backups.mkdir()
    endpoint, login = sync_server
    package = back_up(SyncClient(endpoint, derive_sync_key(login)).sync, backups, keep=1, now=datetime.now(UTC))

    mcp.call("delete_notes", ids=[note_id])
    phone.sync()
    assert len(phone.col.find_notes("")) == 1

    # Restore as the README describes: import the package on one device, then upload it.
    path = phone.col.path
    phone.col.close()
    unpack(package, tmp_path / "phone" / "collection.anki2")
    phone.col = Collection(path)
    assert phone.col.sync_collection(phone.auth, sync_media=False).required == Required.FULL_SYNC
    phone.replace_server_collection()

    [note] = mcp.call("get_notes", ids=[note_id])["notes"]
    assert note["fields"] == {"Front": "France", "Back": "Paris"}
    assert mcp.call("search_notes", query="")["total"] == 2
