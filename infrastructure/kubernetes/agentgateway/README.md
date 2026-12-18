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
| `/jellyfin/mcp` | [jellyfin-mcp](../../../services/jellyfin/jellyfin-mcp/README.md) | Keys with role `jellyfin-reader`: nine read-only tools |
| `/google-calendar/mcp` | Google's [Calendar MCP server](https://developers.google.com/workspace/calendar/api/guides/configure-mcp-server) | Keys with `"google_calendar": "reader"`: five read-only tools |

A new route also needs an egress rule in `gateway/networkpolicy.yaml`, and its path in `gateway/httproute-tailnet.yaml` if tailnet clients use it. In the cluster, only the internal Envoy Gateway may reach the proxy.

## Secrets
Create these by hand, before deploying the route that needs them.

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
4. Copy jellyfin-mcp's bearer token. Update both copies when rotating it.
   ```bash
   kubectl -n jellyfin get secret jellyfin-mcp-http-token -o json \
     | jq '{apiVersion, kind, type, data, metadata: {name: .metadata.name, namespace: "agents"}}' \
     | kubectl create -f -
   ```
5. Give a key the `jellyfin-reader` role. Without it, the key sees no Jellyfin tools. This keeps the key and its hash:
   ```bash
   kubectl -n agents get secret agentgateway-api-keys -o json \
     | jq '.data.laptop |= (@base64d | fromjson | .metadata.role = "jellyfin-reader" | tojson | @base64)' \
     | kubectl replace -f -
   ```

## Google Calendar
Do this before deploying the route.

1. In a Google Cloud project, enable the APIs: `gcloud services enable calendar-json.googleapis.com calendarmcp.googleapis.com --project=PROJECT_ID` (or use the console).
2. Under **Google Auth Platform**, set the audience and publish the app. An **External** app left in **Testing** expires its refresh token after 7 days.
3. Create an OAuth client of type **Desktop app** and download its JSON.
4. From this directory, sign in. This creates the `google-calendar-mcp-credentials` Secret. Then delete the download.
   ```bash
   python3 -I google-oauth.py ~/Downloads/client_secret_XXX.json
   rm ~/Downloads/client_secret_XXX.json
   ```
5. Give a key access:
   ```bash
   kubectl -n agents get secret agentgateway-api-keys -o json \
     | jq '.data.laptop |= (@base64d | fromjson | .metadata.google_calendar = "reader" | tojson | @base64)' \
     | kubectl replace -f -
   ```

To cut off access, remove the app under [your Google account's connections](https://myaccount.google.com/connections).

Event text can come from anyone who sends an invite, so treat it as untrusted input to an agent.

## Checking it
```bash
kubectl -n agents get gateway,httproute,agentgatewaybackend,agentgatewaypolicy
# From a tailnet device; expect 401 (no key).
curl -s -o /dev/null -w '%{http_code}\n' https://agents.labmatt.com/vikunja/mcp
```

With a key that has the `jellyfin-reader` role, `tools/list` on `/jellyfin/mcp` shows nine tools, without `jellyfin_libraries` or `jellyfin_download_link`.
