# snakmox

OpenTofu for everything running on `snakmox`, the Proxmox host formerly named
`snakAssistant`.

| Guest | ID | Address | Purpose |
|---|---|---|---|
| `home-assistant` (VM) | 100 | `192.168.0.15` | Home Assistant OS |
| `adguard` (container) | 101 | `192.168.0.53` | DNS for the house |

`snakassistant.labmatt.com` points at Home Assistant, not this host, so it kept
its name.

## Deploy

```bash
cp terraform.tfvars.example terraform.tfvars
# Fill in proxmox_token_secret and ssh_public_key
./tofu.sh init
./tofu.sh plan
```

**Read the plan before applying.** The first one should import
`home_assistant`, create `adguard`, and destroy nothing. The Home Assistant VM
has `prevent_destroy` set, so a plan that would replace it fails.

State is encrypted and stored in Cloudflare R2. Set up the Keychain first
([instructions](../../README.md#keychain-setup)).

## Proxmox API token

In the Proxmox web UI at `https://100.64.0.17:8006`:

1. Datacenter → Users → Add
   - User name: `terraform`, Realm: `pve`
2. Datacenter → Permissions → Add → User Permission
   - Path: `/`, User: `terraform@pve`, Role: `Administrator`, Propagate: checked
3. Datacenter → API Tokens → Add
   - User: `terraform@pve`, Token ID: `tofu-YYYY-MM` (the current one is `tofu-2026-12`), Privilege Separation: **unchecked**
   - Copy the secret immediately into Bitwarden and `terraform.tfvars`

## Rebuilding Home Assistant from scratch

Only needed if the VM is lost and there is no backup to restore. Remove the
`import` block in `home-assistant.tf` first.

SSH into `snakmox` and run:
```bash
# Download the HAOS image
wget -P /tmp https://github.com/home-assistant/operating-system/releases/download/17.1/haos_ova-17.1.qcow2.xz

# Decompress
xz -d /tmp/haos_ova-17.1.qcow2.xz

# Import into VM (run after ./tofu.sh apply creates the VM)
/usr/sbin/qm importdisk 100 /tmp/haos_ova-17.1.qcow2 local
/usr/sbin/qm set 100 --scsihw virtio-scsi-pci --scsi0 local:100/vm-100-disk-2.raw,discard=on
```

> **Note:** The disk name (`vm-100-disk-2.raw`) may differ if the VM has been reprovisioned.
> Check with `ls /var/lib/vz/images/100/` and update `home-assistant.tf` accordingly.

## Accessing Home Assistant

- Local: `http://192.168.0.15:8123`
- Tailnet: `https://snakassistant.labmatt.com`
