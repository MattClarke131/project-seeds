# json-exporter

Turns JSON APIs into Prometheus metrics:

- **Jellyfin:** playback sessions, from `/Sessions`.
- **gluetun:** VPN status and exit IP.
- **Cloudflare R2:** size of each bucket, once an hour.

The chart itself is Flux-managed (`helmrelease.yaml`). Only the Secrets
below stay a manual step - they're excluded from the kustomization the same
as `renovate-github-token`/`newt-auth` are.

The `render-config` init container reads the Secrets at pod startup and
substitutes them into a templated config on a shared volume. Restart the
deployment after changing one.

## Jellyfin token

To (re)create the `json-exporter-jellyfin-token` Secret:

```zsh
echo -n "Jellyfin API key: "
read -s JF_KEY
echo
kubectl create secret generic json-exporter-jellyfin-token \
  --namespace=observability \
  --from-literal=token="$JF_KEY"
unset JF_KEY
```

Generate the API key itself via the Jellyfin admin dashboard:
Dashboard → API Keys → **+**.

## Cloudflare token

Create the token in the Cloudflare dashboard with one permission:
Account → Account Analytics → Read, limited to this account. The account ID
is on the R2 overview page. Then create or replace the
`json-exporter-cloudflare` Secret:

```zsh
{
  read -s "CF_TOKEN?Cloudflare API token: "; echo
  read -s "CF_ACCOUNT?Cloudflare account ID: "; echo
  if [[ -n "$CF_TOKEN" && -n "$CF_ACCOUNT" ]]; then
    kubectl delete secret json-exporter-cloudflare -n observability --ignore-not-found
    kubectl create secret generic json-exporter-cloudflare \
      --namespace=observability \
      --from-literal=token="$CF_TOKEN" \
      --from-literal=account-id="$CF_ACCOUNT"
  else
    echo "One was blank, nothing changed."
  fi
  unset CF_TOKEN CF_ACCOUNT
}
```

If the token stops working, the Needs Action dashboard lists the R2 metric
under "Monitoring is blind" within about 3 hours.
