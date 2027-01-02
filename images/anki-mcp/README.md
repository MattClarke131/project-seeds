# anki-mcp image

An MCP (Model Context Protocol) server for the Anki collection on our sync server. Built on Anki's official `anki` library, and deployed from [services/anki/anki-mcp](../../services/anki/anki-mcp/README.md).

Each tool syncs with the sync server first, then works on a local copy of the collection. A tool that changes something syncs again before it answers. The server never uploads a whole collection.

It signs in with the account's session key, not its password. The sync server derives that key as the SHA-1 hash of `name:password`, and Anki's sync server has no other token. The key is masked in returned errors and logs.

## Layout
```
pyproject.toml, uv.lock        # dependencies; anki matches the sync server's ANKI_VERSION
src/anki_mcp/config.py         # environment settings and the session key derivation
src/anki_mcp/auth.py           # the bearer token check on every path of the MCP port
src/anki_mcp/redact.py         # masks the key and token in returned errors and logs
src/anki_mcp/collection.py     # local collection, sync and full sync choices
src/anki_mcp/backup.py         # the anki-backup job
src/anki_mcp/metrics.py        # Prometheus metrics for tool calls and syncs
src/anki_mcp/monitoring.py     # /health and /metrics, on their own port
src/anki_mcp/server.py         # registers tools, and the HTTP entry point
src/anki_mcp/tools/            # one module per topic: decks, notes, note types, tags
tests/                         # unit tests; also check the gateway allowlist and Anki version
tests/integration/             # real sync clients against a real sync server
```

The same image holds `anki-backup`, the daily and monthly jobs in [services/anki/anki-backup](../../services/anki/anki-backup/README.md).

## Settings
| Variable | Meaning |
|---|---|
| `ANKI_SYNC_ENDPOINT` | Sync server URL |
| `ANKI_SYNC_HKEY` | The account's session key: the SHA-1 hash of `name:password`, 40 lowercase hex characters |
| `ANKI_MCP_TOKEN` | Server only: callers must send it as `Authorization: Bearer <token>`. At least 32 characters |
| `ANKI_COLLECTION_DIR` | Local copy, default `/data` |
| `PORT` | HTTP port, default `8080`. MCP is served at `/mcp` |
| `METRICS_PORT` | Port for `/health` and `/metrics`, default `9090`. Needs no token |
| `ANKI_BACKUP_DIR` | `anki-backup` only: where packages go, default `/backup` |
| `ANKI_BACKUP_KEEP` | `anki-backup` only: how many to keep, default `60` |
| `ANKI_BACKUP_MEDIA` | `anki-backup` only: `true` includes images and audio, default off |

## Development
```sh
uv sync --locked
uv run pytest                     # everything
uv run pytest -m "not integration"  # unit tests only
```

The integration tests start the sync server bundled in the `anki` wheel. A second client plays the phone: it seeds cards, syncs, and checks what arrived. CI runs them against the sync server image in `services/anki/deployment.yaml` instead, by setting `ANKI_TEST_SYNC_ENDPOINT`. A PR that changes `images/anki-sync-server` tests the image it builds.

To try the server by hand, run a sync server in one terminal:
```sh
SYNC_USER1=alice:not-a-secret SYNC_BASE="$(mktemp -d)" SYNC_PORT=18080 uv run python -m anki.syncserver
```
In the other, use the key that server derives from its login:
```sh
export ANKI_SYNC_ENDPOINT=http://127.0.0.1:18080/
export ANKI_SYNC_HKEY=$(printf %s alice:not-a-secret | shasum -a 1 | cut -d' ' -f1)
export ANKI_MCP_TOKEN=$(openssl rand -hex 32)
ANKI_COLLECTION_DIR="$(mktemp -d)" PORT=18081 METRICS_PORT=18082 uv run anki-mcp
```

## Adding a tool
Add it to `READ_TOOLS` or `WRITE_TOOLS` in `tests/test_tools.py` and to the allowlist in `infrastructure/kubernetes/agentgateway/gateway/anki-mcp.yaml`, and give it an integration test marked `@pytest.mark.tool("<name>")`. The tests fail until all three match the server.

## Releases
GitHub Actions runs the unit tests and the integration tests on every PR and publishes `ghcr.io/mattclarke131/anki-mcp:<version>` on `main`, with the version from `pyproject.toml`. Renovate bumps the `anki` library together with the sync server.

Bump the version in `pyproject.toml`, `uv.lock` and the manifests in `services/anki` with every change to the image, including Renovate's. Nodes don't pull a tag they already have, so a reused version never deploys. CI checks this.
