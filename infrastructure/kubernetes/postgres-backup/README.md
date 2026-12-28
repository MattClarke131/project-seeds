# Postgres backups

Nightly `pg_dump` of both Postgres clusters to the R2 bucket `labmatt-cluster-backup`.

| Job | Cluster | Time (UTC) |
|---|---|---|
| `postgres-dump` | `database/postgres` | 05:20 |
| `immich-db-dump` | `immich/immich-db` | 05:40 |

Each run lands in `<cluster>/daily/<time>/`. About once a week it is also stored in
`<cluster>/weekly/<time>/`. One copy of both clusters was about 90 MB in December 2026.

- **New databases** are included automatically.
- **Skipped:** databases ending in `-log` or `-cache`, Grafana (its dashboards are in git), and the rows of autobrr's release history.
- **Not included:** Immich's photos, role passwords and other Secrets.

## Retention

The newest 7 daily and 4 weekly runs are kept. Each job dumps, uploads, reads the upload
back to compare it, and only then deletes old runs. A failed run deletes nothing.

A 6-day bucket lock stops anything, including the job's own key, from deleting or
overwriting recent copies. It must stay below the 7 days in `scripts/upload.sh`, or pruning fails.
Never add a lifecycle rule that deletes objects: it would keep deleting while backups are broken.

`PostgresBackupNotSucceeding` fires after 26 hours without a success.

## Setup

Do this before Flux first applies this folder.

1. Create a private R2 bucket named `labmatt-cluster-backup`.
2. In the bucket's Settings → Bucket lock rules, add a rule with an empty prefix and a
   retention of 6 days.
3. Under R2 → Manage API Tokens, create a token named `cluster-backup`:
   - Permission: **Object Read & Write**
   - Scope: **Apply to specific buckets only** → that bucket
4. Generate a long passphrase in Bitwarden. Save the R2 keys and endpoint there too.
   **Without the passphrase, no backup can be restored.**
5. Run [`./setup-secrets.sh`](setup-secrets.sh).

The [etcd off-site copy](../etcd-backup/README.md#off-site-copy) also uses `scripts/upload.sh` and
a copy of `r2-credentials`. After changing the R2 key or passphrase, copy the Secret there again.

## Run a backup now

```bash
kubectl create job -n postgres-backup --from=cronjob/postgres-dump "postgres-dump-$(date +%s)"
kubectl create job -n postgres-backup --from=cronjob/immich-db-dump "immich-db-dump-$(date +%s)"
```

## Restore

1. Install rclone with `brew install rclone`, then set up access. Each prompt hides its value.

   ```bash
   export RCLONE_CONFIG_R2_TYPE=s3 RCLONE_CONFIG_R2_PROVIDER=Cloudflare
   export RCLONE_CONFIG_DUMPS_TYPE=crypt RCLONE_CONFIG_DUMPS_REMOTE=r2:labmatt-cluster-backup
   export RCLONE_CONFIG_DUMPS_FILENAME_ENCRYPTION=off RCLONE_CONFIG_DUMPS_DIRECTORY_NAME_ENCRYPTION=false
   read -rs RCLONE_CONFIG_R2_ENDPOINT && export RCLONE_CONFIG_R2_ENDPOINT
   read -rs RCLONE_CONFIG_R2_ACCESS_KEY_ID && export RCLONE_CONFIG_R2_ACCESS_KEY_ID
   read -rs RCLONE_CONFIG_R2_SECRET_ACCESS_KEY && export RCLONE_CONFIG_R2_SECRET_ACCESS_KEY
   read -rs PASSPHRASE
   export RCLONE_CONFIG_DUMPS_PASSWORD=$(printf '%s' "$PASSPHRASE" | rclone obscure -)
   ```

2. Pick a run that has a `COMPLETE` file and download it.

   ```bash
   rclone lsf -R --include COMPLETE dumps:postgres
   rclone copy dumps:postgres/daily/<time> ./restore
   ```

3. Restore into a new database first, never over the live one.

   ```bash
   primary=$(kubectl get pod -n database -l cnpg.io/cluster=postgres,cnpg.io/instanceRole=primary -o name)
   kubectl exec -n database "$primary" -c postgres -- createdb restore_test
   kubectl exec -i -n database "$primary" -c postgres -- \
     pg_restore --exit-on-error -d restore_test < ./restore/vikunja.dump
   ```

4. Check the data, then drop `restore_test` and delete `./restore`. The files are not encrypted.

After losing a whole cluster, recreate the role Secrets and the empty `-log`, `-cache` and
`grafana` databases before starting the apps.
