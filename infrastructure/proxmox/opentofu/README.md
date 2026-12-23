# Proxmox Kubernetes Cluster

OpenTofu configuration for provisioning Talos Linux VMs on Proxmox cluster.

## State encryption

The state holds the cluster's private keys, so it is encrypted with a passphrase.
Use `./tofu.sh` instead of `tofu` here: it reads the passphrase from the macOS
Keychain, then runs `tofu` with whatever arguments you gave it. Plain `tofu`
fails with `This state file is encrypted`.

On a new Mac, copy the passphrase from Bitwarden into the Keychain (it prompts):
```bash
security add-generic-password -a "$USER" -s tofu-proxmox-state -w
```

The state is a local, gitignored file. Keep `terraform.tfstate` backed up, and the
passphrase in Bitwarden: one is useless without the other.

## Provisioning

Deploy the cluster VMs:
```bash
./tofu.sh init
./tofu.sh apply
```

## Bootstrap Cluster

The talosconfig is rendered on demand from OpenTofu state via `./tofu.sh output` —
it is not written to disk automatically. Materialize it straight to
talosctl's default lookup path first:
```bash
./tofu.sh output -raw talosconfig > ~/.talos/config
```
Re-run that whenever the cluster's certs are regenerated (e.g. an apply that
recreates `talos_machine_secrets`), or `~/.talos/config` goes stale and
`talosctl` fails with `x509: certificate signed by unknown authority`.

Initialize Kubernetes and generate kubeconfig:
```bash
# Bootstrap etcd and control plane
talosctl bootstrap --nodes 10.0.10.30

# Generate kubeconfig for kubectl access
talosctl kubeconfig --nodes 10.0.10.30 --force

# Verify cluster
kubectl get nodes
```
