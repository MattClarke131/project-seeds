# anki-mcp

Lets AI assistants read the Anki collection through agentgateway at `/anki/mcp`. Code and tests live in [images/anki-mcp](../../../images/anki-mcp/README.md).

- **Tools:** `list_decks`.
- **Sync target:** the throwaway server in [services/anki-test](../../anki-test/README.md). Untested code never syncs real cards.
- **State:** an `emptyDir` copy of the collection. After a restart, the first tool call downloads it again.
- **Network policy:** only the agentgateway proxy may connect. The pod reaches only DNS and the test sync server.
- **Probes:** they run inside the container, so no node process can reach the tools. The server has no login of its own, so this policy is its only gate.

## Secret

Live-only. Create it before deploying: the `anki` Flux Kustomization waits for this pod. The value is the test server's fake login.

```sh
kubectl -n anki create secret generic anki-mcp-sync-login --from-literal=user=alice:not-a-secret
```

## Checking it

```sh
kubectl -n anki port-forward svc/anki-mcp 8080:8080
curl -s http://127.0.0.1:8080/health   # ok
curl -s http://127.0.0.1:8080/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -H 'MCP-Protocol-Version: 2025-11-25' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_decks","arguments":{}}}'
```

Through the gateway, see [its README](../../../infrastructure/kubernetes/agentgateway/README.md).
