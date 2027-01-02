# anki-mcp

Lets AI assistants read, add, edit and delete Anki cards through agentgateway at `/anki/mcp`. Code and tests live in [images/anki-mcp](../../../images/anki-mcp/README.md).

- **Read tools:** `list_decks`, `search_notes`, `get_notes`, `list_note_types`, `list_tags`.
- **Write tools:** `create_deck`, `add_notes`, `update_note`, `delete_notes`, `rename_deck`, `delete_deck`, `add_tags`, `remove_tags`. The gateway offers them only to keys with `"anki": "editor"`.
- **Sync target:** the real sync server, with a session key for the same account as the phone. The integration tests cover every tool before a change merges.
- **State:** an `emptyDir` copy of the collection. After a restart, the first tool call downloads it again.
- **Saving changes:** a write tool syncs, makes its change and syncs again before it answers. If the second sync fails, it drops its copy of the collection and reports an error, so a failed change never appears later.
- **Backups:** [anki-backup](../anki-backup/README.md) saves the collection daily. Its README has the restore steps and how to back up before a large change.
- **Full syncs:** it downloads when the sync server needs a full sync, and never uploads a whole collection.
- **Login:** every request to port 8080 needs a bearer token, which agentgateway adds. Without it the server answers `401`, even through `kubectl port-forward`.
- **Ports:** 8080 serves the tools, to the agentgateway proxy only. 9090 serves `/health` and `/metrics` without a token, to the node (for probes) and Prometheus only. The pod reaches only DNS and the sync server.
- **Health:** `/health` fails when port 8080 stops answering, so Kubernetes restarts a hung server. It does not check the sync server.
- **Metrics:** tool calls by tool, result and duration, and syncs by result. They hold no deck names, searches or card content. The [PodMonitor](../../../infrastructure/kubernetes/observability/services/anki-mcp-podmonitor.yaml) scrapes them, and the Needs Action dashboard shows a row when the latest sync failed.

## Secrets

Live-only. Create both before deploying: the `anki` Flux Kustomization waits for this pod.

### `anki-mcp-sync-key`

The value is the session key the sync server derives for the account: the SHA-1 hash of `name:password`. It never expires and gives full access to the real cards, so treat it like the password. This derives it from the sync server's own login without printing either:

```sh
kubectl -n anki delete secret anki-mcp-sync-key --ignore-not-found
kubectl -n anki get secret anki-sync-secret -o jsonpath='{.data.user1}' | base64 -d \
  | shasum -a 1 | cut -d' ' -f1 | tr -d '\n' \
  | kubectl -n anki create secret generic anki-mcp-sync-key --from-file=hkey=/dev/stdin
```

Changing the account password changes the key. Run the same commands then, and restart the pod:

```sh
kubectl -n anki rollout restart deploy/anki-mcp
```

### `anki-mcp-http-token`

The bearer token callers must send. This generates it without printing it:

```sh
openssl rand -hex 32 | tr -d '\n' \
  | kubectl -n anki create secret generic anki-mcp-http-token --from-file=token=/dev/stdin
```

agentgateway needs a copy in `agents`; see [its README](../../../infrastructure/kubernetes/agentgateway/README.md#secrets). To rotate the token, delete both Secrets, create them again and restart the pod.

## Checking it

```sh
kubectl -n anki port-forward svc/anki-mcp 8080:8080
TOKEN=$(kubectl -n anki get secret anki-mcp-http-token -o jsonpath='{.data.token}' | base64 -d)
curl -s http://127.0.0.1:8080/mcp \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -H 'MCP-Protocol-Version: 2025-11-25' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_decks","arguments":{}}}'
unset TOKEN
```

Without the `Authorization` header, the same request gets `401`.

Health and metrics are on the pod, not the Service:

```sh
kubectl -n anki port-forward deploy/anki-mcp 9090:9090
curl -s http://127.0.0.1:9090/health   # ok
curl -s http://127.0.0.1:9090/metrics
```

Through the gateway, see [its README](../../../infrastructure/kubernetes/agentgateway/README.md).
