# Proxmox Kubernetes Cluster

OpenTofu configuration for provisioning Talos Linux VMs on Proxmox cluster.

## State encryption

The state holds the cluster's private keys, so it is encrypted with a passphrase.
Use `./tofu.sh` instead of `tofu` here: it reads the secrets from the macOS
Keychain, then runs `tofu` with whatever arguments you gave it.

The state is stored in Cloudflare R2. On a new Mac, set up the Keychain first
([instructions](../../README.md#keychain-setup)). Keep the passphrase in Bitwarden:
the state is useless without it.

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
Re-run that after [rotating the Talos API CA](#rotate-the-talos-api-ca), or
`~/.talos/config` goes stale and `talosctl` fails with
`x509: certificate signed by unknown authority`.

Initialize Kubernetes and generate kubeconfig:
```bash
# Bootstrap etcd and control plane
talosctl bootstrap --nodes 10.0.10.30

# Generate kubeconfig for kubectl access
talosctl kubeconfig --nodes 10.0.10.30 --force

# Verify cluster
kubectl get nodes
```

## Rotate the Talos API CA

This replaces only the CA behind `talosctl`. Apps keep running. Never replace
`talos_machine_secrets` to rotate, because that regenerates every cluster
secret at once.

Many of these files hold private keys, and `rotate-ca` prints them. Work in a
private directory, and delete it when done.

1. Back up etcd, the talosconfig, and the state:
   ```bash
   umask 077 && mkdir ~/ca-rotation
   ../../kubernetes/etcd-backup/snapshot-now.sh
   cp ~/.talos/config ~/ca-rotation/talosconfig.old
   ./tofu.sh state pull > ~/ca-rotation/state.old.json
   ```
2. Rotate. Run it with `--dry-run=true` first:
   ```bash
   talosctl rotate-ca --dry-run=false --kubernetes=false \
     --with-docs=false --with-examples=false \
     --control-plane-nodes 10.0.10.30,10.0.10.40,10.0.10.50 \
     --worker-nodes 10.0.10.31,10.0.10.32,10.0.10.41,10.0.10.42,10.0.10.51,10.0.10.52 \
     -e 10.0.10.30,10.0.10.40,10.0.10.50 -n 10.0.10.30 \
     -o ~/ca-rotation/talosconfig.new > ~/ca-rotation/rotate.log 2>&1
   cp ~/ca-rotation/talosconfig.new ~/.talos/config
   ```
3. Reissue the `etcd-backup` credential. See the
   [etcd-backup README](../../kubernetes/etcd-backup/README.md#setup).
4. Export the live secrets from a control plane node:
   ```bash
   talosctl -n 10.0.10.50 get machineconfig v1alpha1 -o jsonpath='{.spec}' \
     > ~/ca-rotation/controlplane.yaml
   talosctl gen secrets --from-controlplane-config ~/ca-rotation/controlplane.yaml \
     -o ~/ca-rotation/secrets.yaml
   ```
5. Import them into state. The plan should correct `talos_version` in place,
   rebuild the boot ISOs, and leave every VM alone:
   ```bash
   ./tofu.sh state rm talos_machine_secrets.cluster
   ./tofu.sh import talos_machine_secrets.cluster ~/ca-rotation/secrets.yaml
   ./tofu.sh plan
   ./tofu.sh apply
   ```

Until step 5 is applied, a rebuilt node boots with the old CA.
