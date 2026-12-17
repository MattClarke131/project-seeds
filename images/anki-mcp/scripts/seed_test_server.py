"""Upload a small fake collection to an empty test sync server.

Run through a port-forward, so it can only reach localhost:
    ANKI_SYNC_ENDPOINT=http://127.0.0.1:8080/ ANKI_SYNC_USER=name:password uv run scripts/seed_test_server.py
"""

import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from anki.collection import Collection

from anki_mcp.collection import Required
from anki_mcp.config import parse_endpoint, parse_login

FAKE_CARDS = {
    "Test::Spanish": [("hola", "hello"), ("gato", "cat")],
    "Test::Capitals": [("France", "Paris")],
}


def main() -> None:
    endpoint = parse_endpoint(os.environ["ANKI_SYNC_ENDPOINT"])
    # A full upload replaces the server's collection, so never aim this at the real server.
    if urlparse(endpoint).hostname not in ("127.0.0.1", "localhost"):
        sys.exit("Refusing: ANKI_SYNC_ENDPOINT must be localhost, through a port-forward to the test server.")
    login = parse_login(os.environ["ANKI_SYNC_USER"])

    with tempfile.TemporaryDirectory() as tmp:
        col = Collection(str(Path(tmp) / "collection.anki2"))
        basic = col.models.by_name("Basic")
        for deck, cards in FAKE_CARDS.items():
            deck_id = col.decks.id(deck)
            for front, back in cards:
                note = col.new_note(basic)
                note["Front"], note["Back"] = front, back
                col.add_note(note, deck_id)

        auth = col.sync_login(login.username, login.password, endpoint)
        out = col.sync_collection(auth, sync_media=False)
        if out.required != Required.FULL_UPLOAD:
            col.close()
            sys.exit("Refusing: the server already has cards. Delete and re-apply the test server to reseed.")
        col.close_for_full_sync()
        col.full_upload_or_download(auth=auth, server_usn=None, upload=True)
        print(f"Uploaded {sum(map(len, FAKE_CARDS.values()))} notes in {len(FAKE_CARDS)} decks.")


if __name__ == "__main__":
    main()
