"""Checks that tie this package to the rest of the repo."""

import asyncio
import re
import tomllib
from pathlib import Path

from anki_mcp.collection import AnkiStore
from anki_mcp.server import build_server

PACKAGE = Path(__file__).parents[1]
REPO = PACKAGE.parents[1]


def test_anki_library_matches_sync_server():
    dockerfile = (REPO / "images/anki-sync-server/Dockerfile").read_text()
    [server_version] = re.findall(r"^ARG ANKI_VERSION=(\S+)$", dockerfile, re.M)
    dependencies = tomllib.loads((PACKAGE / "pyproject.toml").read_text())["project"]["dependencies"]
    assert f"anki=={server_version}" in dependencies


def test_manifests_run_this_version():
    version = tomllib.loads((PACKAGE / "pyproject.toml").read_text())["project"]["version"]
    images = [
        image
        for path in (REPO / "services/anki").rglob("*.yaml")
        for image in re.findall(r"image: (ghcr\.io/mattclarke131/anki-mcp\S*)", path.read_text())
    ]
    assert set(images) == {f"ghcr.io/mattclarke131/anki-mcp:{version}"}


def test_every_tool_has_an_integration_test(tmp_path):
    marked = set()
    for path in (PACKAGE / "tests/integration").glob("test_*.py"):
        marked |= set(re.findall(r'@pytest\.mark\.tool\("([a-z_]+)"\)', path.read_text()))
    store = AnkiStore(tmp_path / "collection.anki2", lambda col: None, lambda col: None)
    tools = {tool.name for tool in asyncio.run(build_server(store).list_tools())}
    assert tools - marked == set()
