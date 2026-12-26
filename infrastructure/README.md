# Infrastructure

Each `opentofu/` directory here is its own OpenTofu root.

## Where state lives

| Root | State | Command |
|---|---|---|
| `snakmox` | Encrypted, in Cloudflare R2 | `./tofu.sh` |
| `proxmox` | Encrypted, local | `./tofu.sh` |
| `cloudflare`, `headscale`, `tunnel` | Not moved yet: plaintext, on the machine that ran them | `tofu` |

`tofu.sh` reads its secrets from the macOS Keychain. It encrypts state before
upload, so R2 never sees plaintext. A root uses R2 when it has a `backend.tf`.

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

## Move a root to R2

1. Copy `snakmox/opentofu/backend.tf` into the root and change `key`.
2. If the root has no `tofu.sh`, link it: `ln -s ../../tofu.sh tofu.sh`
3. Copy the state. Drop the variable if the local state is already encrypted.
   ```bash
   TOFU_READ_PLAINTEXT_STATE=1 ./tofu.sh init -migrate-state
   ```
4. Confirm that the plan shows no changes:
   ```bash
   ./tofu.sh plan
   ```
5. Delete the local `terraform.tfstate` and `terraform.tfstate.backup`. Migration
   leaves a plaintext copy in the backup file.
