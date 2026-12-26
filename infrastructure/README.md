# Infrastructure

Each `opentofu/` directory here is its own OpenTofu root.

## Where state lives

| Root | State | Command |
|---|---|---|
| `snakmox` | Encrypted, in Cloudflare R2 | `./tofu.sh` |
| `proxmox` | Encrypted, local | `./tofu.sh` |
| `cloudflare`, `headscale`, `tunnel` | Not moved yet: plaintext, on the machine that ran them | `tofu` |

`tofu.sh` reads secrets from the macOS Keychain, then runs `tofu`. State is
encrypted before upload, so R2 never sees plaintext.

Roots link to the settings in `shared/`:

- `encryption.tf` encrypts state and plans.
- `backend.tf` stores state in R2, under the root's `state_name`.

## R2 setup

Create the state bucket by hand. OpenTofu can't safely store the state of the
bucket that holds its state.

1. In the Cloudflare dashboard, go to Billing → Billable Usage and create budget
   alerts at $0.01 and $5. R2 has no hard spending limit, and alerts arrive a day late.
2. Create a private bucket named `labmatt-tofu-state`. Never add a lifecycle rule
   that deletes objects: it could remove live state.
3. Under R2 → Manage API Tokens, create a token:
   - Permission: **Object Read & Write**
   - Scope: **Apply to specific buckets only** → `labmatt-tofu-state`
4. Save the access key ID, secret access key and endpoint in Bitwarden.

## Keychain setup

Copy these from Bitwarden on each new Mac. Each command prompts for its value:

```bash
security add-generic-password -a "$USER" -s tofu-proxmox-state -w         # state passphrase, all roots
security add-generic-password -a "$USER" -s tofu-r2-access-key-id -w
security add-generic-password -a "$USER" -s tofu-r2-secret-access-key -w
security add-generic-password -a "$USER" -s tofu-r2-endpoint -w           # https://<account id>.r2.cloudflarestorage.com
```

State is useless without the passphrase, so keep it in Bitwarden.
