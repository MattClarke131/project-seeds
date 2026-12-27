"""A backup brings back what was deleted, on every device."""

import time
from datetime import UTC, datetime
from pathlib import Path

from anki.collection import Collection

from anki_mcp.backup import back_up, media_digests, unpack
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
    unpack(package, Path(path))
    phone.col = Collection(path)
    assert phone.col.sync_collection(phone.auth, sync_media=False).required == Required.FULL_SYNC
    phone.replace_server_collection()

    [note] = mcp.call("get_notes", ids=[note_id])["notes"]
    assert note["fields"] == {"Front": "France", "Back": "Paris"}
    assert mcp.call("search_notes", query="")["total"] == 2


def test_backup_downloads_media_without_changing_the_server(phone, empty_phone, sync_server, tmp_path):
    def sync_phone_media(client):
        client.col.sync_media(client.auth)
        while client.col.media_sync_status().active:
            time.sleep(0.05)

    phone.add_note("Capitals", "France", '<img src="paris.jpg">')
    phone.col.media.write_data("paris.jpg", b"eiffel")
    phone.replace_server_collection()
    sync_phone_media(phone)

    endpoint, login = sync_server
    client = SyncClient(endpoint, derive_sync_key(login))
    package = back_up(client.sync, tmp_path / "monthly", 1, datetime.now(UTC), client.download_media)

    unpack(package, tmp_path / "restored.anki2")
    assert (tmp_path / "restored.media" / "paris.jpg").read_bytes() == b"eiffel"
    empty_phone.sync()
    sync_phone_media(empty_phone)
    assert media_digests(tmp_path / "restored.media") == media_digests(
        tmp_path / "empty-phone" / "collection.media"
    )
