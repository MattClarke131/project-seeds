# agentgateway

[agentgateway](https://agentgateway.dev) is a Kubernetes Gateway API proxy for agent traffic. One gateway fronts MCP servers and requires an API key. Tailnet clients reach it at `https://agents.labmatt.com`; other sources get 403.

## Layout
- **`controller/`**: namespace, both Helm charts (CRDs, then controller) and the controller's network policy. Flux Kustomization `agentgateway`, which waits for `envoy-gateway`.
- **`gateway/`**: the `agent-gateway` Gateway, its proxy settings, routes and policies. Flux Kustomization `agentgateway-gateway`, which waits for the first so the CRDs exist.

## Gateway API version
The CRDs come from envoy-gateway. Check [agentgateway's supported versions](https://agentgateway.dev/docs/kubernetes/latest/release-notes/versions/) before bumping either chart:

```bash
kubectl get crd gateways.gateway.networking.k8s.io -o yaml | grep bundle-version
```

## Routes
| Path | Backend | Access |
|---|---|---|
| `/grafana/mcp` | [grafana-mcp](../observability/grafana-mcp/README.md), with its own Secret steps | Keys with `"grafana": "reader"`: read-only Prometheus and Loki tools |
| `/vikunja/mcp` | Vikunja's [built-in MCP server](https://vikunja.io/help/mcp) | Set by the Vikunja token's permissions |

A new route also needs an egress rule in `gateway/networkpolicy.yaml`, and its path in `gateway/httproute-tailnet.yaml` if tailnet clients use it. In the cluster, only the internal Envoy Gateway may reach the proxy.

## Secrets
Create both by hand, before the first deploy.

1. In Vikunja, open Settings → MCP and create a token with the **Typed tools read + write** preset, or **Read only** to block changes. Tokens cannot be edited later.
2. Store it for the proxy:
   ```bash
   read -rs "VIKUNJA_TOKEN?Vikunja token: "
   kubectl -n agents create secret generic vikunja-mcp-token \
     --from-file=Authorization=<(printf %s "$VIKUNJA_TOKEN")
   unset VIKUNJA_TOKEN
   ```
3. Generate a gateway key. The cluster gets only its hash.
   ```bash
   KEY=$(openssl rand -hex 32)
   HASH=$(printf %s "$KEY" | shasum -a 256 | cut -d' ' -f1)
   kubectl -n agents create secret generic agentgateway-api-keys \
     --from-literal=laptop="{\"keyHash\":\"sha256:$HASH\"}"
   security add-generic-password -a "$USER" -s agentgateway -w "$KEY"  # macOS Keychain
   unset KEY HASH
   ```

## Checking it
```bash
kubectl -n agents get gateway,httproute,agentgatewaybackend,agentgatewaypolicy
# From a tailnet device; expect 401 (no key).
curl -s -o /dev/null -w '%{http_code}\n' https://agents.labmatt.com/vikunja/mcp
```
