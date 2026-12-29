# Upgrade Talos

Move the nine nodes to a new Talos version, one node at a time. Plan on about 2 to 3 minutes per node with optional apps stopped (step 3), and over 10 minutes for the first node with everything running. The control planes add etcd checks.

## Step 0: preflight

Complete the [preflight checklist](preflight-checklist.md) with `--host all`, including both safety snapshots. Use a name such as `pre-talos-v1.15.0`.

## Step 1: refresh the node images

1. Merge the `talos_version` bump and pull `main`.
2. Apply it from `infrastructure/proxmox/opentofu`:
   ```bash
   ./tofu.sh apply -parallelism=1
   ```
   Expected: the plan replaces only `local_file` and `null_resource` entries (27 for nine nodes) and no `proxmox_virtual_environment_vm`. Stop if a VM appears. The apply rewrites ISO files on the Proxmox hosts. It does not touch running nodes.
3. Print the install image for each role:
   ```bash
   ./tofu.sh console <<< local.control_plane_install_image
   ./tofu.sh console <<< local.worker_install_image
   ```
   Expected: the new version tag on both. Always upgrade with these images, not a node's current one. Each role has its own extension set (`iscsi-tools`, plus `i915` on workers), and a wrong image drops them.
4. Optional: cache the image on every node first, one at a time.
   ```bash
   talosctl -n <node-ip> image pull --namespace system <image>
   ```
   Expected: the pull ends without error. This takes 10 to 150 seconds per node, and the upgrade skips the download.

## Step 2: watch it

Run this in a second terminal for the whole upgrade. It only reads.

```bash
scripts/talos-status.py --hold <nodes you cordoned by hand>
```

Expected: each node moves through drain + install, reboot, ready + verify and pods settling, then shows done.

## Step 3 (optional): stop apps first

Skip this to keep apps running. Expect a slow first node, because drained pods pull images onto `razlo`, whose single disk saturates. Nodes took 11 minutes or more that way, and about 2 minutes with apps stopped.

1. Note what you change so you can undo it. Suspend Flux for each optional app group, and always for `database`. Flux otherwise wakes a hibernated database mid-upgrade.
   ```bash
   flux suspend kustomization database -n flux-system
   flux suspend kustomization <group> -n flux-system   # and any HelmRelease the group owns
   ```
2. Scale the apps to 0 and suspend their CronJobs.
   ```bash
   kubectl scale deploy,sts -n <namespace> --all --replicas=0
   kubectl patch cronjob <name> -n <namespace> -p '{"spec":{"suspend":true}}'
   ```
3. Hibernate each CNPG cluster once nothing connects to it.
   ```bash
   kubectl annotate cluster <name> -n <namespace> cnpg.io/hibernation=on
   ```
   Expected: its pods disappear and its volumes stay `Bound`. Nothing backs these databases up (#111), so take a dump first if the data matters.
4. Keep the optional apps off until step 6. Leave monitoring and `ntfy` on if you want alerts.

## Step 4: upgrade the workers

Order: `livio`, `nicholas`, then `razlo`, each host's workers before the next. Use the node's IP from `locals.tf`. For `-e`, use a control plane other than the node being upgraded, because a node cannot proxy its own reboot.

1. Optional: keep drained pods off `razlo` until its turn.
   ```bash
   kubectl cordon k8s-razlo-w1 k8s-razlo-w2
   ```
2. Before each worker, check the cluster is healthy.
   ```bash
   kubectl get nodes
   kubectl get pods -A | grep -v -E 'Running|Completed'
   ```
   Expected: every node `Ready` and no pods listed.
3. If the node runs a CNPG primary that is awake, move it.
   ```bash
   kubectl cnpg promote <cluster> <replica-instance> -n <namespace>
   ```
   Expected: the primary now runs on another node. Skip this when the database is hibernated.
4. Drain.
   ```bash
   kubectl drain k8s-<node> --ignore-daemonsets --delete-emptydir-data --timeout=15m
   ```
   Expected: `node/k8s-<node> drained`. It takes about 15 seconds with apps stopped.
5. Upgrade.
   ```bash
   talosctl -n <node-ip> -e <other-control-plane-ip> upgrade --image <worker image> --drain=false --progress plain
   ```
   Expected: the node installs and reboots, then reports it is back. This takes 1 to 2 minutes. Messages such as `stopAllServices task completed` and `unavailable, retrying` during the reboot are normal.
6. Verify.
   ```bash
   kubectl get node k8s-<node>
   talosctl -n <node-ip> get extensions
   ```
   Expected: `Ready` on the new version, with `iscsi-tools` listed (and `i915` on `livio-w1`).
7. Record the new image in the node's config. `talosctl upgrade` does not do this.
   ```bash
   talosctl -n <node-ip> patch mc -p '{"machine":{"install":{"image":"<image>"}}}'
   ```
   Expected: `Applied configuration without a reboot`. Use this merge patch. A JSON patch fails on configs with several documents. A node built on Talos 1.14 or later has an `UnattendedInstallConfig` document instead, so patch that:
   ```bash
   talosctl -n <node-ip> patch mc -p '{"apiVersion":"v1alpha1","kind":"UnattendedInstallConfig","installer":{"image":"<image>"}}'
   ```
8. Uncordon and let pods settle.
   ```bash
   kubectl uncordon k8s-<node>
   kubectl get pods -A | grep -v -E 'Running|Completed'
   ```
   Expected: the list empties within a few minutes. It can take 10 minutes or more on `razlo`, so wait rather than restart anything.

If you cordoned the `razlo` workers, uncordon each one just before its own upgrade, so `razlo` is the last host to take load.

## Step 5: upgrade the control planes

Do the three control planes one at a time, with the etcd leader last. Repeat step 4 with the control plane image, and skip step 3.

1. Find the leader.
   ```bash
   talosctl -n <control-plane-ips> etcd status
   ```
   Expected: three members on the same revision, with one marked leader.
2. Before and after each control plane, check etcd.
   ```bash
   talosctl -n <control-plane-ips> etcd status
   talosctl -n <control-plane-ip> etcd alarm list
   ```
   Expected: three members in step, and no alarms. Do not start the next control plane until this passes. Two members down stops the API.

## Step 6: restore

1. Wake the databases and wait until each shows all instances ready.
   ```bash
   kubectl annotate cluster <name> -n <namespace> cnpg.io/hibernation=off --overwrite
   kubectl get cluster.postgresql.cnpg.io -A
   ```
2. Resume Flux, with `database` first.
   ```bash
   flux resume kustomization database -n flux-system
   flux resume kustomization <group> -n flux-system --wait=false
   ```
3. Scale the apps back up and unsuspend the CronJobs, a group at a time. Wait for pods to settle between groups, because starting everything at once saturates `razlo`'s disk.

## Step 7: verify

```bash
kubectl get nodes -o wide
talosctl -n <control-plane-ips> etcd status
flux get kustomizations
kubectl get pods -A | grep -v -E 'Running|Completed'
```

Expected: every node `Ready` on the new version, three etcd members in step, nothing suspended or failing, and no unhealthy pods. Then delete the ZFS safety snapshots as described in the [preflight checklist](preflight-checklist.md).

## Step 8: rebuild the VM templates

Rebuild the template on each Proxmox host with the new version, as described in [Talos setup](../bootstrap/talos.md). New nodes boot from the template, and an older Talos version can reject the config that OpenTofu generates for the new one.

## If a node fails

- **Drain hangs:** find the pod or disruption budget holding it. Fix that or uncordon the node.
- **Slow boot or slow pods:** wait. Starting pods on `razlo` can take 10 minutes or more.
- **Node does not return:** open its VM console in Proxmox. Talos falls back to the previous version if the new one fails to boot.
- **Node returns but misbehaves:** `talosctl -n <node-ip> rollback`.
- **Stop on the first failure.** Leave a worker cordoned and finish tomorrow. Fix a control plane before stopping, because one more failure leaves etcd without quorum.
