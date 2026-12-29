# Talos setup

Preparing the Talos Linux disk image for Kubernetes node deployment.

## Overview
Talos is an immutable OS, meaning it is read-only and cannot be modified after deployment. Configuration is managed via a declarative YAML file that is applied at boot time.

### Who owns which extensions

**The template must have every extension baked in at build time.** A `qm clone` copies the template's disk as-is. Talos only runs its install-to-disk step - the one that would apply the installer image below - if it doesn't yet consider the disk "installed". A cloned disk already qualifies as installed, so Talos skips that step and just boots whatever the template already had. This bit the real fleet once - see #16.

`infrastructure/proxmox/opentofu/cluster.tf` still resolves each role's extension set into a schematic and feeds it into the `UnattendedInstallConfig` installer image:
- Control planes: `qemu-guest-agent`, `iscsi-tools`
- Workers: `qemu-guest-agent`, `iscsi-tools`, `i915` (see `locals.tf`)

Treat that as documentation of intent, not as something that takes effect on its own. It only matters for a genuinely fresh (non-cloned) install, or if a node is manually re-upgraded via `talosctl upgrade --image=<installer image>` later. Plain clones - which is every real fleet node - never pick it up.

Every host has one template, shared by its control plane and all its workers (see `template_vm_id` in `terraform.tfvars`). So the template must be built with the **union** of every role's extensions: `qemu-guest-agent`, `iscsi-tools`, `i915`. `i915` ends up on every node this way, including control planes - that's fine, it's just an unused driver on any node without the GPU passed through (see the GPU passthrough section below).

**If the extension set in `cluster.tf` ever changes, you must rebuild the template** (Steps 1-2 below) before cloning any new node from it. Nothing enforces this automatically - a stale template clones silently, with whatever extensions it happened to have. Remember to rebuild.

`vms.tf`'s VM resources don't have an `agent` block. Nothing needs agent-discovered IPs - every node's static IP is already known up front (`locals.control_plane_nodes`/`worker_nodes`). See #16.

## Steps
### Step 1: Get Talos Linux Image
Run these steps on **each** proxmox host

1. Get the schematic ID for the template's extension set - the union from "Who owns which extensions" above:
```bash
curl -s -X POST https://factory.talos.dev/schematics \
  -H "Content-Type: application/json" \
  -d '{
    "customization": {
      "systemExtensions": {
        "officialExtensions": [
          "siderolabs/qemu-guest-agent",
          "siderolabs/iscsi-tools",
          "siderolabs/i915"
        ]
      }
    }
  }'
```
This returns a schematic `id`. It changes if you ever change the extension list above - re-run this and rebuild the template (Step 2) when that happens.

2. Download the image (`nocloud`, not `bare-metal`, because it includes cloud-init support which Talos uses for initial configuration - `raw.xz` format):
```bash
curl -L https://factory.talos.dev/image/<schematic-id>/<talos-version>/nocloud-amd64.raw.xz \
  -o /var/lib/vz/template/iso/talos-<talos-version>-nocloud-amd64.raw.xz
```
Pick `<talos-version>` deliberately (check https://github.com/siderolabs/talos/releases for current supported versions, and check the version isn't EOL - Talos generally supports the latest ~3 minor versions). Update `locals.talos_version` in `infrastructure/proxmox/opentofu/locals.tf` to match once every node in the fleet is actually on this version - not before.

3. Unpack the raw disk image:
```bash
unxz /var/lib/vz/template/iso/talos-<talos-version>-nocloud-amd64.raw.xz
```

### Step 2: Create VM template
Run these steps on **each** proxmox host

**NOTE:** Each node needs a unique template ID. The Proxmox cluster syncs VM IDs across nodes.
So we will need to increment the template ID for each node. (e.g., 10000, 20000, 30000, ...) - see `terraform.tfvars` for the current `template_vm_id` per host.

**If rebuilding an existing template** (not a fresh setup), destroy the old one first - safe as long as the running VMs are full ZFS clones, not linked clones (verify with `zfs list -o name,origin -t volume`; an empty `origin` column means full clone, safe to destroy the template independently):
```bash
qm destroy <template-id>
```

1. Create a VM template using the Talos raw disk image. Increment the `10000` ID for each node:

```bash
qm create 10000 \
  --name talos-template \
  --memory 4096 \
  --cores 4 \
  --cpu host \
  --net0 virtio,bridge=vmbr0 \
  --scsi0 local-zfs:0,import-from=/var/lib/vz/template/iso/talos-<talos-version>-nocloud-amd64.raw \
  --boot order=scsi0 \
  --scsihw virtio-scsi-pci \
  --bios ovmf \
  --machine q35 \
  --efidisk0 local-zfs:1,efitype=4m,pre-enrolled-keys=0 \
  --agent enabled=1 \
  --template
```

**`--cpu host` matters even though Terraform's `clone` resource sets it again on
every real fleet VM** (`cpu.type = "host"` in `vms.tf`, so production nodes are
unaffected either way): a VM cloned straight from this template with plain
`qm clone` - e.g. for scratch testing - silently inherits the template's own
CPU model instead, defaulting to `kvm64` if unset here. `kvm64` boots Talos
1.13's kernel into an immediate panic (`This program can only be run on
AMD64 processors`) with no indication why. Set it on the template so a
manual clone behaves the same as a Terraform-managed one.

**`--machine q35` is required**, not optional, even if you don't need GPU passthrough on this particular host: PCIe passthrough (`hostpci` with `pcie=1`) only works on `q35` machine type, and this is set at template-creation time - it's not something Terraform or a later `qm set` can cleanly retrofit onto VMs already cloned from a `pc`/`i440fx` template. Missing this flag was the cause of a real passthrough failure during the `livio-w1` GPU work (silent until the VM was actually rebooted with `hostpci0` attached).

2. Resize template disk to 50GB. Run this on each host, incrementing each VM ID:
```bash
qm resize 10000 scsi0 50G
```

3. Verify the templates:
```bash
pvesh get /cluster/resources --type vm
```

4. Update terraform.tfvars with the correct template IDs, and node_names for each node:
```hcl
proxmox_nodes = [
  {
    node_name        = "pve1"
    template_id = 10000
  },
  {
    node_name        = "pve2"
    template_id = 20000
  },
  {
    node_name        = "pve3"
    template_id = 30000
  }
]
```

5. Any VMs cloned from this template before the rebuild are unaffected (full clones are independent), but won't have the new image until they're individually destroyed and recreated (`tofu apply -replace='proxmox_virtual_environment_vm.worker["<key>"]'` or `.control_plane["<key>"]`) so they clone fresh from the corrected template. Control plane nodes need extra care - check `talosctl etcd status` first; recreating the current etcd leader forces a leader election, which is safe but should be deliberate, not batched in with worker rebuilds.

## GPU passthrough (Proxmox `hostpci`)
Separate from the Talos image entirely - see `services/jellyfin/README.md` and `infrastructure/proxmox/opentofu/vms.tf` (`gpu_passthrough` resource / `local.gpu_passthrough_worker_key`) for how the physical GPU gets attached to `k8s-livio-w1` specifically. Two gotchas worth knowing:
- The Terraform provider's native `hostpci` block doesn't work with API tokens (Proxmox bug - see comments in `vms.tf`), so it's applied via a `qm set` provisioner instead.
- `hostpci` is not hot-pluggable - setting it via `qm set` on an already-running VM updates the config but doesn't attach the device until a full `qm stop`/`qm start` (not just an in-guest reboot).
