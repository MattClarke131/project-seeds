"""What the client sees when a sync can't work, and that a refused sync changes nothing on the server."""

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from anki_mcp.collection import Required
from anki_mcp.config import Login, derive_sync_key


def test_wrong_key_is_reported_without_showing_it(connect, sync_server, caplog):
    endpoint, login = sync_server
    wrong = Login(login.username, "wrong-password")
    with pytest.raises(ToolError, match="rejected the key in ANKI_SYNC_HKEY") as error:
        connect(endpoint, wrong).call("list_decks")
    assert derive_sync_key(wrong) not in str(error.value)
    assert derive_sync_key(wrong) not in caplog.text


def test_unreachable_server_is_reported(connect, sync_server, unused_port):
    _, login = sync_server
    endpoint = f"http://127.0.0.1:{unused_port}/"
    with pytest.raises(ToolError, match=f"Could not reach the sync server at {endpoint}"):
        connect(endpoint, login).call("list_decks")


def test_emptied_server_is_not_filled_from_the_local_copy(phone, mcp, empty_phone):
    phone.add_note("Capitals", "France", "Paris")
    phone.replace_server_collection()
    mcp.call("list_decks")

    empty_phone.replace_server_collection()

    with pytest.raises(ToolError, match="never uploads a whole collection"):
        mcp.call("list_decks")
    assert empty_phone.sync() == Required.NO_CHANGES
    assert empty_phone.col.note_count() == 0
