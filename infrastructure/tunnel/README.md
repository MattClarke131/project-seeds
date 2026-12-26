# Pangolin Tunnel
https://docs.pangolin.net/self-host/quick-install

## Hetzner VPS Setup

### OpenTofu
`opentofu/` manages the server, its floating IP and its SSH key. State is encrypted and stored in Cloudflare R2. Set up the Keychain first ([instructions](../README.md#keychain-setup)).

`opentofu/terraform.tfvars` (gitignored):
```hcl
hcloud_token   = "<Hetzner token>" # read-only is enough to plan; applying needs write
ssh_public_key = "<public key as shown in Hetzner>"
```

```bash
cd infrastructure/tunnel/opentofu
./tofu.sh init
./tofu.sh plan
```

`user_data`, `ssh_keys` and `public_net` are in `ignore_changes`, so a plain apply never replaces the server. Changes to them only take effect on a deliberate rebuild, which destroys the server first:
```bash
./tofu.sh apply -replace=hcloud_server.edge_proxy
```

### Configure DNS Records
1. Create A record for pangolin dashboard: `pangolin.labmatt.com` → Hetzner floating IP
2. Create A records for service endpoints: `mattflix.labmatt.com` → Hetzner floating IP
3. Set to DNS only (gray cloud) in Cloudflare

### Configure Firewall Rules
```bash
sudo ufw allow 22/tcp   # SSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 51820/udp
sudo ufw allow 21820/udp
sudo ufw enable
```

### Install Pangolin
```bash
curl -fsSL https://static.pangolin.net/get-installer.sh | bash
sudo ./installer
```

Follow prompts:
- Base domain: `labmatt.com`
- Dashboard subdomain: `pangolin.labmatt.com`
- Email: your email for Let's Encrypt
- Create admin account

### Configure Access Rules
1. Enable "Use Platform SSO"
2. Create Rule: "Block Access" "Path" "/metrics" (priority 1)
3. Create Rule: "Bypass Auth" "Country" "United States" (priority 2)

## Kubernetes Cluster Setup

### Deploy Newt Connector

1. Create namespace:
```bash
kubectl create namespace tunnel
```

2. Create secret with auth credentials (get from Pangolin dashboard):
```bash
kubectl create secret generic newt-auth \
  --from-literal=endpoint=https://pangolin.labmatt.com \
  --from-literal=id=<newt-id-from-dashboard> \
  --from-literal=secret=<newt-secret-from-dashboard> \
  -n tunnel
```

3. Deploy Newt (using manual deployment, Helm chart is broken):
```bash
kubectl apply -f infrastructure/kubernetes/tunnel/newt/deployment.yaml
```

4. Verify connection:
```bash
kubectl get pods -n tunnel
kubectl logs -n tunnel -l app=newt
```

Site should show "Online" in Pangolin dashboard.

## Managing Resources via Blueprints

What's exposed through Pangolin (resources, targets, access rules) is
tracked in git as [Blueprints](https://docs.pangolin.net/manage/blueprints)
under [`infrastructure/tunnel/blueprints/`](blueprints/README.md) - one
YAML file per resource, applied by hand through the dashboard's
Settings > Blueprints page. See that directory's README for the
workflow, why it's one file per resource, and the Blueprint schema
gotchas.
