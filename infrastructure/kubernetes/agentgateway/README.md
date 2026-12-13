# agentgateway

[agentgateway](https://agentgateway.dev) is a Kubernetes Gateway API proxy for agent traffic. One internal gateway fronts MCP servers and requires an API key.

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
| `/vikunja/mcp` | Vikunja's [built-in MCP server](https://vikunja.io/help/mcp) | Set by the Vikunja token's permissions |

A new route also needs an egress rule in `gateway/networkpolicy.yaml`. The proxy accepts no in-cluster traffic, so clients connect by port-forward.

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
kubectl -n agents port-forward svc/agent-gateway 8080:8080
# In another terminal; expect 401 (no key).
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/vikunja/mcp
```

Connect Claude Code through the port-forward:
```bash
AGENTGATEWAY_API_KEY=$(security find-generic-password -s agentgateway -w)
claude mcp add --transport http vikunja http://127.0.0.1:8080/vikunja/mcp \
  --header "Authorization: Bearer $AGENTGATEWAY_API_KEY"
```
