# grafana-mcp

The official [Grafana MCP server](https://github.com/grafana/mcp-grafana). Agents use it to query Prometheus and Loki through [agentgateway](../../agentgateway/README.md), at `https://agents.labmatt.com/grafana/mcp`.

## Access
- **Token:** a `Viewer` service account token, held by agentgateway. `Viewer` can query every data source and view dashboards.
- **Tools:** data source, Prometheus and Loki tools only, with write tools off.
- **Keys:** only an agentgateway key with `"grafana": "reader"` in its metadata sees the tools.

Loki holds every pod's logs, so give the access only to keys that need it.

## Secrets
Do both by hand, before the first deploy.

1. In Grafana, open Administration → Users and access → Service accounts. Add an account with the `Viewer` role, then add a token to it.
2. Store the token for the proxy:
   ```bash
   read -rs "GRAFANA_TOKEN?Grafana token: "
   kubectl -n agents create secret generic grafana-mcp-token \
     --from-file=token=<(printf %s "$GRAFANA_TOKEN")
   unset GRAFANA_TOKEN
   ```
3. Grant a key access. This keeps the key, its hash and its other metadata:
   ```bash
   kubectl -n agents get secret agentgateway-api-keys -o json \
     | jq '.data.laptop |= (@base64d | fromjson | .metadata.grafana = "reader" | tojson | @base64)' \
     | kubectl replace -f -
   ```

## Checking it
```bash
kubectl -n observability rollout status deployment/grafana-mcp
# From a tailnet device; expect 401 (no key).
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://agents.labmatt.com/grafana/mcp
```

With a granted key, `tools/list` shows the tools in [grafana-mcp.yaml](../../agentgateway/gateway/grafana-mcp.yaml).
