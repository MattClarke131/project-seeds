"""Real sync clients against a real sync server.

Set ANKI_TEST_SYNC_ENDPOINT to use a running server, as CI does with the image built from the PR.
Otherwise this starts the sync server bundled in the `anki` wheel.
"""

import asyncio
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from anki.collection import Collection

from anki_mcp.collection import AnkiStore, Required, SyncClient
from anki_mcp.config import Login, derive_sync_key, parse_endpoint, parse_login
from anki_mcp.server import build_server

TEST_LOGIN = "alice:not-a-secret"


def pytest_collection_modifyitems(items):
    here = Path(__file__).parent
    for item in items:
        if here in Path(item.fspath).parents:
            item.add_marker(pytest.mark.integration)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for_health(endpoint: str) -> None:
    deadline = time.monotonic() + 30
    while True:
        try:
            with urllib.request.urlopen(endpoint + "health", timeout=2):
                return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)


@pytest.fixture(scope="session")
def sync_server(tmp_path_factory) -> tuple[str, Login]:
    if endpoint := os.environ.get("ANKI_TEST_SYNC_ENDPOINT"):
        yield parse_endpoint(endpoint), parse_login(os.environ.get("ANKI_TEST_SYNC_USER", TEST_LOGIN))
        return
    port = free_port()
    env = os.environ | {
        "SYNC_USER1": TEST_LOGIN,
        "SYNC_BASE": str(tmp_path_factory.mktemp("sync-server")),
        "SYNC_HOST": "127.0.0.1",
        "SYNC_PORT": str(port),
    }
    proc = subprocess.Popen([sys.executable, "-m", "anki.syncserver"], env=env, stderr=subprocess.DEVNULL)
    try:
        endpoint = f"http://127.0.0.1:{port}/"
        wait_for_health(endpoint)
        yield endpoint, parse_login(TEST_LOGIN)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


class Phone:
    """A second sync client, playing the phone: it seeds cards and checks what arrived."""

    def __init__(self, path: Path, endpoint: str, login: Login) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.col = Collection(str(path))
        self.auth = self.col.sync_login(login.username, login.password, endpoint)

    def replace_server_collection(self) -> None:
        """Full upload, so each test starts from this collection whatever earlier tests left."""
        self.col.close_for_full_sync()
        try:
            self.col.full_upload_or_download(auth=self.auth, server_usn=None, upload=True)
        finally:
            self.col.reopen(after_full_sync=True)
        self.pause()

    def sync(self) -> Required.ValueType:
        """Sync as the phone would, downloading when the server needs a full sync. Returns what was required."""
        out = self.col.sync_collection(self.auth, sync_media=False)
        if out.required in (Required.FULL_DOWNLOAD, Required.FULL_SYNC):
            self.col.close_for_full_sync()
            try:
                self.col.full_upload_or_download(auth=self.auth, server_usn=None, upload=False)
            finally:
                self.col.reopen(after_full_sync=True)
        self.pause()
        return out.required

    def pause(self) -> None:
        """Anki misses a change made in the same millisecond as a sync. People are slower than that; tests aren't."""
        time.sleep(0.002)

    def add_note(self, deck: str, front: str, back: str, note_type: str = "Basic") -> int:
        note = self.col.new_note(self.col.models.by_name(note_type))
        note["Front"], note["Back"] = front, back
        self.col.add_note(note, self.col.decks.id(deck))
        return note.id


class Mcp:
    """The MCP server, called the way the gateway calls it, with its own local copy of the collection."""

    def __init__(self, path: Path, endpoint: str, login: Login) -> None:
        client = SyncClient(endpoint, derive_sync_key(login))
        self.store = AnkiStore(path, client.sync, client.push)
        self.server = build_server(self.store)

    def call(self, tool: str, **arguments):
        return asyncio.run(self.server.call_tool(tool, arguments)).structured_content


@pytest.fixture
def phone(tmp_path, sync_server):
    phone = Phone(tmp_path / "phone" / "collection.anki2", *sync_server)
    yield phone
    phone.col.close()


@pytest.fixture
def mcp(tmp_path, sync_server):
    mcp = Mcp(tmp_path / "mcp" / "collection.anki2", *sync_server)
    yield mcp
    mcp.store.close()


@pytest.fixture
def empty_phone(tmp_path, sync_server):
    phone = Phone(tmp_path / "empty-phone" / "collection.anki2", *sync_server)
    yield phone
    phone.col.close()


@pytest.fixture
def connect(tmp_path):
    """Start an MCP server with a chosen endpoint and login."""
    servers = []

    def start(endpoint: str, login: Login) -> Mcp:
        servers.append(Mcp(tmp_path / f"mcp-{len(servers)}" / "collection.anki2", endpoint, login))
        return servers[-1]

    yield start
    for server in servers:
        server.store.close()


@pytest.fixture
def unused_port() -> int:
    return free_port()
