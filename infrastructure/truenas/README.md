# TrueNAS

## Configuring TrueNAS reporting
Reporting > Exporters > Add
- Type: GRAPHIE
- Destination IP:
- Destination Port:
- Namespace: truenas

## Custom reporting scripts
1. Copy scripts from the `scripts` directory to the TrueNAS server at `/mnt/<pool>/scripts/`
2. Make the scripts executable:
```bash
chmod +x /mnt/<pool>/scripts/*.sh
```
3. Set up a cron job in the TrueNAS UI.
- Advanced Settings > Cron Jobs > Add
- Command: `/mnt/<pool>/scripts/send_zpool_metrics.sh`
- Schedule: Every Minute (or as desired)
- User: root

Add a second cron job the same way for disk health:
- Command: `/mnt/<pool>/scripts/send_smart_metrics.sh`
- Schedule: Custom, `*/2 * * * *`. graphite-exporter drops samples after 5 minutes, so keep it under that.
- User: root (`smartctl` needs it)

## Before rebooting/updating TrueNAS
Scale every Deployment backed by an iSCSI PVC to 0 first. Scale back to 1 once TrueNAS is reachable again. A reboot with an iSCSI session still open can force the volume's filesystem read-only, and it doesn't self-heal on its own. NFS-backed pods don't need this.

Find the current list:
```bash
kubectl get pvc -A -o json | jq -r '.items[] | select(.spec.storageClassName=="truenas-iscsi") | "\(.metadata.namespace)/\(.metadata.name)"'
```

## Boot drive

sleipnir boots from the `boot-pool` ZFS pool, separate from the data pool.

| Drive | Serial | Location |
|---|---|---|
| Samsung 850 EVO 120 GB | `S21WNXAH154519L` | Optical bay, in a SATA caddy |

The config is [backed up daily](#config-backup). After a big settings change, run a
backup by hand instead of waiting for the next one.

**Replace a working boot drive** (no reinstall):
1. Connect the new drive. Shut down first if it goes in the optical bay.
2. If it is a used SSD, clear it first. This erases it, so check the serial:
   `sudo blkdiscard -f -v /dev/disk/by-id/<drive>`. A full SSD that was never
   trimmed took about 900 ms per write here, and 0.2 ms after clearing.
3. Attach it to the boot pool under System > Boot. This also erases the drive.
4. Wait for the resilver to finish with 0 errors.
5. Restart and confirm that sleipnir boots from the new drive.
6. Detach the old drive.

**Recover from a dead boot drive:**
1. Slide the data drives out so the installer can't select them.
2. Install the same TrueNAS release that the config came from, or a later patch of it.
3. Shut down, push the data drives back in, and start up.
4. [Fetch and decrypt the newest config](#restore), then upload it. It restores the pool key,
   shares, users, and SSH keys.
5. If the data pool is missing, use Import Pool, never Create Pool.

## Config backup

`scripts/backup_config.sh` saves the TrueNAS config to the R2 bucket `labmatt-sleipnir-backup`
every day. The archive holds the settings database, the secret seed that decrypts the passwords
and pool key in it, and the SSH keys of the admin users.

- **Encryption:** sleipnir has only the public key, so it can't decrypt its own backups. The
  private key is in Bitwarden. **Without it, no backup can be restored.**
- **Retention:** the newest 31 daily and 12 monthly copies. A failed run deletes nothing.
- **Lock:** a 30-day bucket lock stops anything, including sleipnir's key, from deleting or
  overwriting recent copies. It must stay below `MIN_AGE_DAYS` in the script, or pruning fails.
  Never add a lifecycle rule that deletes objects: it would keep deleting while backups are broken.
- **Alert:** `TrueNASConfigBackupNotSucceeding` fires after 26 hours without a success.

### Setup

1. Create a private R2 bucket named `labmatt-sleipnir-backup`. Add a bucket lock rule with an
   empty prefix and a retention of 30 days.
2. Create an R2 token named `sleipnir-backup` with **Object Read & Write** on that bucket only.
3. In TrueNAS, go to Credentials > Backup Credentials > Cloud Credentials > Add:
   - Name: `sleipnir-backup`
   - Provider: Amazon S3
   - Access Key ID and Secret Access Key: from the token
   - Endpoint URL (under Advanced Settings): `https://<account id>.r2.cloudflarestorage.com`

   Verify Credential may fail, because the token can't list buckets. Save it anyway.
4. On a Mac, create the key pair (`brew install gnupg` first):
   ```bash
   mkdir -m 700 /tmp/key-new /tmp/key-test
   gpg --homedir /tmp/key-new --batch --passphrase '' --quick-generate-key sleipnir-config-backup default default never
   gpg --homedir /tmp/key-new --armor --export sleipnir-config-backup >| infrastructure/truenas/scripts/config-backup.pub.asc
   gpg --homedir /tmp/key-new --armor --export-secret-keys sleipnir-config-backup | pbcopy
   ```
   Paste the private key into the **Notes** field of a Bitwarden secure note. Other fields drop the line breaks,
   which breaks the key.

   Test the saved copy. Run this, then paste the note from Bitwarden. Nothing shows while you paste, and the key
   stays out of the shell history:
   ```bash
   echo 'Paste the key, then press Enter:'; stty -echo; sed '/END PGP PRIVATE KEY BLOCK/q' | gpg --homedir /tmp/key-test --import; stty echo
   echo it-works | gpg --homedir /tmp/key-test --trust-model always --recipient-file infrastructure/truenas/scripts/config-backup.pub.asc --encrypt | gpg --homedir /tmp/key-test --decrypt
   ```
   Only after it prints `it-works`, delete the local copies:
   ```bash
   pbcopy < /dev/null
   rm -rf /tmp/key-new /tmp/key-test
   ```
5. Copy `backup_config.sh`, `send_zpool_metrics.sh` and `config-backup.pub.asc` to
   `/mnt/sleipnir/scripts/`, owned by root.
6. Run `sudo /mnt/sleipnir/scripts/backup_config.sh` once and check that it succeeds.
7. Add a cron job for `/mnt/sleipnir/scripts/backup_config.sh`, daily at 06:00, as root.

### Restore

1. In the Cloudflare dashboard, download the newest file under `daily/`.
2. Run this, then paste the private key from Bitwarden:
   ```bash
   mkdir -m 700 /tmp/key-test
   echo 'Paste the key, then press Enter:'; stty -echo; sed '/END PGP PRIVATE KEY BLOCK/q' | gpg --homedir /tmp/key-test --import; stty echo
   ```
   Then decrypt the file:
   ```bash
   gpg --homedir /tmp/key-test --output config.tar --decrypt <file>.tar.gpg
   ```
3. Upload `config.tar` under System > Advanced Settings > Manage Configuration > Upload File.
   TrueNAS restarts afterwards.
4. Delete `config.tar`, which holds the pool key in plain text, and `/tmp/key-test`.

## ZFS snapshot policy (sleipnir/k8s)

Protects against write mistakes (bad rollout, corrupted upgrade, wrong
`rm`) on the `nfs-provisioner` storage class - not against drive failure
(RAIDZ2 already covers that) and not a substitute for off-site backup
(see #111). Snapshots are copy-on-write, so cost is proportional to churn
between snapshots, not dataset size - negligible at this pool's scale.

**What's covered:** everything provisioned by the `nfs-provisioner`
storage class lives under `sleipnir/k8s`, so recursive snapshots on that
dataset catch it all - Postgres, Prometheus, Loki, Grafana, Immich's DB,
Jellyfin's config/library-index PVC, and every other app's config PVC on
that class.

**What's NOT covered:** any volume outside `sleipnir/k8s`, most notably
the bulk media library. `jellyfin-media` and the `*arr` apps' media PVCs
bind to the statically-provisioned `media-standard` PV
(`services/downloads-standard/pv-media-standard.yaml`), which points at
NFS export `/mnt/sleipnir/media-standard` - a separate dataset entirely.
Media files get no snapshot coverage from this policy.

Data Protection > Periodic Snapshot Tasks > Add
- Dataset: `sleipnir/k8s`
- Recursive: yes
- Naming schema: `auto-%Y-%m-%d_%H-%M`
- Schedule 1 (hourly): every hour, keep for 48 hours
- Schedule 2 (daily): once a day, keep for 30 days

Add both as separate Periodic Snapshot Tasks on the same dataset - TrueNAS
doesn't support mixed retention within a single task.

## ZFS snapshot policy (sleipnir/k8s-iscsi)

`sleipnir/k8s-iscsi` is a sibling dataset to `sleipnir/k8s`, not a child
of it - the `truenas-iscsi` storage class (democratic-csi, #13) provisions
here instead of `nfs-provisioner`, so nothing above reaches it. It holds
the `downloads-standard` config PVCs #13 migrated off `nfs-provisioner`
for RWOP safety, plus `cwa-library-iscsi` - Calibre-Web-Automated's actual
book library, not just its config. Same write-mistake exposure as #100
started with, on a separate dataset, so it gets the same policy:

Data Protection > Periodic Snapshot Tasks > Add
- Dataset: `sleipnir/k8s-iscsi`
- Recursive: yes
- Naming schema: `auto-%Y-%m-%d_%H-%M`
- Schedule 1 (hourly): every hour, keep for 48 hours
- Schedule 2 (daily): once a day, keep for 30 days

Same two-task-per-dataset split as above.

### Runbook: before a major stateful upgrade

Moved to the [preflight checklist](../../docs/runbook/preflight-checklist.md#2-safety-snapshots). Its safety snapshots section covers the manual `zfs snapshot` on both datasets.
