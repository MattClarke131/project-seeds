# etcd Backup

Daily `talosctl etcd snapshot` of the cluster's etcd, kept 14 days on
TrueNAS-backed NFS storage. Etcd is already a 3-node HA quorum (livio-cp,
nicholas-cp, razlo-cp) so a single disk failure doesn't lose cluster state on
its own - this covers the remaining cases: a bad operation, correlated
failure, or losing quorum outright.

## Setup

The `etcd-backup-talosconfig` secret is committed empty and must be populated
manually after this namespace exists. Use a scoped `os:etcd:backup` role
rather than the fleet's admin talosconfig - it grants only the etcd snapshot
API call, nothing else:

```bash
talosctl -n 10.0.10.40 config new /tmp/etcd-backup-talosconfig \
  --roles os:etcd:backup --crt-ttl 87600h

kubectl create secret generic etcd-backup-talosconfig -n etcd-backup \
  --from-file=talosconfig=/tmp/etcd-backup-talosconfig \
  --dry-run=client -o yaml | kubectl apply -f -

rm /tmp/etcd-backup-talosconfig
```

## Storage

Snapshots live on a static NFS PV ([`pv.yaml`](pv.yaml)) that points at a fixed
TrueNAS folder. It needs no provisioner, and a recreated PVC rebinds to the
same snapshots. If the PVC is deleted, the PV stays `Released` and must be
deleted too, so that Flux can recreate both. `Retain` keeps the files.

## Off-site copy

The `etcd-offsite` job runs at 03:30 UTC. It checks that day's snapshot against its built-in
checksum, compresses and encrypts it, and uploads it to `etcd/` in the R2 bucket
`labmatt-cluster-backup`. Encryption matters because only Secrets are encrypted inside a snapshot.

It shares its bucket, passphrase, upload script and retention (7 daily, 4 weekly) with the
[Postgres backups](../postgres-backup/README.md). Copy their credentials once, before Flux
first applies the job. This prints no values:

```bash
kubectl get secret -n postgres-backup r2-credentials -o json |
  jq '{apiVersion, kind, type, data, metadata: {name: .metadata.name, namespace: "etcd-backup"}}' |
  kubectl apply -f -
```

Repeat it after changing the R2 key or passphrase.

To upload now, run the command below. It uploads today's (UTC) snapshot, so before 03:00 UTC,
or for a fresh copy, run [`snapshot-now.sh`](snapshot-now.sh) first.

```bash
kubectl create job -n etcd-backup --from=cronjob/etcd-offsite "etcd-offsite-$(date +%s)"
```

## On-demand snapshot

Run [`snapshot-now.sh`](snapshot-now.sh) before a risky change. It runs the
CronJob as a one-off Job, prints its logs, and exits non-zero on failure. The
snapshot file is named by date, so it replaces that day's 03:00 snapshot.

## Restore

If TrueNAS is gone, set up rclone as in the
[Postgres restore steps](../postgres-backup/README.md#restore), then download a run that has a
`COMPLETE` file. The download is not encrypted, so delete `./restore` afterwards.

```bash
rclone lsf -R --include COMPLETE dumps:etcd
rclone copy dumps:etcd/daily/<time> ./restore
gunzip ./restore/etcd.db.gz
```

Recovery also needs the original Talos machine secrets, which hold the key for the Secrets
in the snapshot. They are in the `infrastructure/proxmox/opentofu` state.

```bash
talosctl bootstrap --recover-from=<snapshot>
```

## Retention

14 daily snapshots - enough to survive a week-long absence plus slack to
notice a silently failed job on return. Cleanup runs as part of the same
CronJob (`find ... -mtime +14 -delete`), not a separate schedule.
