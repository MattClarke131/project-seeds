# Infrastructure

Each `opentofu/` directory here is its own OpenTofu root.

## Where state lives

| Root | State | Command |
|---|---|---|
| `snakmox` | R2 bucket `labmatt-tofu-snakmox` | `./tofu.sh` |
| `proxmox` (the `gung-ho-guns` Proxmox cluster) | R2 bucket `labmatt-tofu-gung-ho-guns` | `./tofu.sh` |
| `cloudflare` | R2 bucket `labmatt-tofu-cloudflare` | `./tofu.sh` |
| `headscale` | R2 bucket `labmatt-tofu-headscale` | `./tofu.sh` |
| `tunnel` | R2 bucket `labmatt-tofu-tunnel` | `./tofu.sh` |

`tofu.sh` reads secrets from the macOS Keychain, then runs `tofu`. State is
encrypted before upload, so R2 never sees plaintext.

Each root's `state.tf` holds its encryption and storage settings. Each root has its
own bucket and key, so it can't reach another root's state.

## R2 setup

Create the buckets by hand. OpenTofu can't safely store the state of the bucket
that holds its state.

1. In the Cloudflare dashboard, go to Billing → Billable Usage and create budget
   alerts at $0.01 and $5. R2 has no hard spending limit, and alerts arrive a day late.
2. Create a private bucket for the root, named `labmatt-tofu-<name>`. Never add a
   lifecycle rule that deletes objects: it could remove live state.
3. Under R2 → Manage API Tokens, create a token named `tofu-<name>`:
   - Permission: **Object Read & Write**
   - Scope: **Apply to specific buckets only** → that bucket
4. Save the access key ID, secret access key and default endpoint in Bitwarden.

## Keychain setup

Copy these from Bitwarden on each new Mac. Each command prompts for its value.

Once, for all roots:

```bash
security add-generic-password -a "$USER" -s tofu-proxmox-state -w   # state passphrase
security add-generic-password -a "$USER" -s tofu-r2-endpoint -w     # https://<account id>.r2.cloudflarestorage.com
```

For each root, where `<name>` is `snakmox`, `gung-ho-guns`, `cloudflare`, `headscale` or `tunnel`:

```bash
security add-generic-password -a "$USER" -s tofu-<name>-r2-access-key-id -w
security add-generic-password -a "$USER" -s tofu-<name>-r2-secret-access-key -w
```

State is useless without the passphrase, so keep it in Bitwarden.
