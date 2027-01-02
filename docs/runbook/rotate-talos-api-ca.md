# Rotate the Talos API CA

Replace the CA that `talosctl` and the nodes use to trust each other. Apps keep running, and no node reboots. This does not rotate the Kubernetes, etcd, or aggregator CAs.

If you also rotate the Kubernetes CA, follow [After a Kubernetes CA rotation](#after-a-kubernetes-ca-rotation). There is no full runbook for that rotation yet.

Never rotate by replacing `talos_machine_secrets`. That regenerates every cluster secret in state at once, while the nodes keep the old ones.

## Step 0: preflight

Complete the [preflight checklist](preflight-checklist.md) with `--host all`, including the etcd snapshot. Skip the ZFS snapshots, because this does not touch stored data.

Do not rebuild a node until step 5 is done. It would boot with the old CA.

## Step 1: back up the credentials

Files in this directory hold private keys. Do not print them.

```bash
umask 077 && mkdir ~/ca-rotation
cp ~/.talos/config ~/ca-rotation/talosconfig.old
infrastructure/proxmox/opentofu/tofu.sh state pull > ~/ca-rotation/state.old.json
```

Expected: both files exist and are not empty.

## Step 2: rotate

1. Do a dry run. The output contains private keys, so send it to a file.
   ```bash
   rotate() {
     talosctl rotate-ca --kubernetes=false --with-docs=false --with-examples=false \
       --control-plane-nodes 10.0.10.30,10.0.10.40,10.0.10.50 \
       --worker-nodes 10.0.10.31,10.0.10.32,10.0.10.41,10.0.10.42,10.0.10.51,10.0.10.52 \
       -e 10.0.10.30,10.0.10.40,10.0.10.50 -n 10.0.10.30 \
       -o ~/ca-rotation/talosconfig.new "$@"
   }
   rotate --dry-run=true > ~/ca-rotation/dry-run.log 2>&1; echo "exit $?"
   grep -E '^> |^  - ' ~/ca-rotation/dry-run.log
   ```
   Expected: `exit 0`, and `OK` or `skipped` for all nine nodes.
2. Rotate.
   ```bash
   rotate --dry-run=false > ~/ca-rotation/rotate.log 2>&1; echo "exit $?"
   grep -E '^> |^  - ' ~/ca-rotation/rotate.log
   ```
   Expected: `exit 0`, and `OK` for all nine nodes in every phase.
3. Install the new talosconfig.
   ```bash
   cp ~/ca-rotation/talosconfig.new ~/.talos/config
   talosctl -n 10.0.10.30,10.0.10.31,10.0.10.32,10.0.10.40,10.0.10.41,10.0.10.42,10.0.10.50,10.0.10.51,10.0.10.52 version --short
   ```
   Expected: a version from all nine nodes.

## Step 3: reissue the etcd-backup credential

1. Follow the setup in the [etcd-backup README](../../infrastructure/kubernetes/etcd-backup/README.md#setup). Until then, the 03:00 snapshot fails.
2. Test it.
   ```bash
   infrastructure/kubernetes/etcd-backup/snapshot-now.sh
   ```
   Expected: the script ends with `OK: job/pre-change-<timestamp> completed`.

## Step 4: import the new CA into state

`tofu.sh` runs from its own directory, so these paths are absolute.

```bash
talosctl -n 10.0.10.50 get machineconfig v1alpha1 -o jsonpath='{.spec}' > ~/ca-rotation/controlplane.yaml
talosctl gen secrets --from-controlplane-config ~/ca-rotation/controlplane.yaml -o ~/ca-rotation/secrets.yaml
infrastructure/proxmox/opentofu/tofu.sh state rm talos_machine_secrets.cluster
infrastructure/proxmox/opentofu/tofu.sh import talos_machine_secrets.cluster ~/ca-rotation/secrets.yaml
```

Expected: `Import successful!`

## Step 5: rebuild the boot ISOs

1. Apply.
   ```bash
   infrastructure/proxmox/opentofu/tofu.sh apply
   ```
   Expected: the plan updates `talos_machine_secrets` in place and replaces only `local_file` and `null_resource` entries (27 for nine nodes). Stop if a `proxmox_virtual_environment_vm` appears. The in-place update corrects `talos_version`, which the import sets to `v1.3`. It keeps the imported secrets.
2. Confirm that state matches the cluster.
   ```bash
   infrastructure/proxmox/opentofu/tofu.sh plan
   infrastructure/proxmox/opentofu/tofu.sh output -raw talosconfig > ~/ca-rotation/talosconfig.tofu
   talosctl --talosconfig ~/ca-rotation/talosconfig.tofu -n 10.0.10.30 version --short
   ```
   Expected: `No changes`, then a version from the node.

## Step 6: clean up

```bash
rm -rf ~/ca-rotation
```

Expected: no output. This deletes the rollback copies, so finish step 5 first.

## If it fails

- **`rotate-ca` stops partway:** do not run it again yet. Nodes accept both CAs until the last phase, so test each node with `talosconfig.old`. `talosconfig.new` is written only at the end, but `rotate.log` contains a copy.
- **The import or plan looks wrong:** do not apply. Restore the old state, then retry step 4.
  ```bash
  infrastructure/proxmox/opentofu/tofu.sh state push -force ~/ca-rotation/state.old.json
  ```
  Expected: no error. The old state still holds the old CA, so step 4 is still required.

## After a Kubernetes CA rotation

Pods that read the CA only at startup reject the API server's new certificate until they restart. Do this as soon as the rotation finishes.

1. Restart `reflector` first. It retries without a pause and floods Loki, at over a million log lines in 10 minutes.
   ```bash
   kubectl rollout restart deployment reflector -n kube-system
   kubectl rollout status deployment reflector -n kube-system
   kubectl logs deployment/reflector -n kube-system --since=1m | grep -c AuthenticationException
   ```
   Expected: `successfully rolled out`, then `0`.
2. Wait 10 minutes, because most pods recover on their own. Then find the ones that still reject the certificate. In Grafana, run this Loki query over the last 5 minutes:
   ```logql
   sum by (namespace, container) (count_over_time({namespace=~".+", namespace!="observability"} |~ `x509: certificate signed by unknown authority|RemoteCertificateValidation` [5m]))
   ```
   Restart each workload it lists, then run it again. Leave Postgres for last, and restart its replicas before the primary. Expected: no results.
3. Check the `observability` pods directly, because Loki logs its own queries and would match.
   ```bash
   for pod in $(kubectl get pods -n observability --field-selector=status.phase=Running -o name); do
     count=$(kubectl logs -n observability "$pod" --all-containers --since=5m | grep 'x509: certificate signed by unknown authority' | grep -vc 'query=')
     [ "$count" -gt 0 ] && echo "$pod: $count"
   done
   ```
   Restart each workload it lists, then run it again. Expected: no output.
