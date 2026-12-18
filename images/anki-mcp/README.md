# anki-mcp image

An MCP (Model Context Protocol) server for the Anki collection on our sync server. Built on Anki's official `anki` library, and deployed from [services/anki/anki-mcp](../../services/anki/anki-mcp/README.md).

Each tool syncs with the sync server first, then works on a local copy of the collection. It never uploads a whole collection.

## Layout
```
pyproject.toml, uv.lock        # dependencies; anki matches the sync server's ANKI_VERSION
src/anki_mcp/config.py         # environment settings
src/anki_mcp/collection.py     # local collection, sync and full sync choices
src/anki_mcp/server.py         # tools, /health and the HTTP entry point
scripts/seed_test_server.py    # fake cards for services/anki-test
tests/                         # pytest; also checks the gateway allowlist
```

## Settings
| Variable | Meaning |
|---|---|
| `ANKI_SYNC_ENDPOINT` | Sync server URL |
| `ANKI_SYNC_USER` | `name:password`, as in the sync server's `SYNC_USER1` |
| `ANKI_COLLECTION_DIR` | Local copy, default `/data` |
| `PORT` | HTTP port, default `8080`. MCP is served at `/mcp` |

## Development
```sh
uv sync --locked
uv run pytest
```

To try it end to end, run Anki's sync server from the same library in one terminal:
```sh
SYNC_USER1=alice:not-a-secret SYNC_BASE="$(mktemp -d)" SYNC_PORT=18080 uv run python -m anki.syncserver
```
Then seed it and start the MCP server in another:
```sh
export ANKI_SYNC_ENDPOINT=http://127.0.0.1:18080/ ANKI_SYNC_USER=alice:not-a-secret
uv run scripts/seed_test_server.py
ANKI_COLLECTION_DIR="$(mktemp -d)" PORT=18081 uv run anki-mcp
```

## Adding a tool
Add it to `EXPECTED_TOOLS` in `tests/test_tools.py` and to the allowlist in `infrastructure/kubernetes/agentgateway/gateway/anki-mcp.yaml`. The tests fail until both match the server.

## Releases
GitHub Actions runs the tests on every PR and publishes `ghcr.io/mattclarke131/anki-mcp:<version>` on `main`, with the version from `pyproject.toml`. Renovate pins the new digest in the Deployment.
