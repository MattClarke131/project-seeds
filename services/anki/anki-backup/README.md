# anki-backup

Saves dated packages of the Anki collection, because a delete made through [anki-mcp](../anki-mcp/README.md) reaches every device.

| Job | Time (UTC) | Images and audio | Keeps | Folder |
|---|---|---|---|---|
| `anki-backup` | daily, 05:00 | no | 60 | `/backup` |
| `anki-backup-monthly` | the 1st, 06:00 | yes | 12 | `/backup/monthly` |

- **How:** it syncs as one more device, with anki-mcp's session key, and downloads the collection. The server's own volume allows only one pod, so the job can't read it directly.
- **What:** `collection-<UTC time>.colpkg`, Anki's own backup format, with notes, cards, scheduling and review history.
- **Images and audio:** monthly only, since they are about 320 MB. No anki-mcp tool changes them, but a delete on one device reaches the others.
- **Check:** each run restores the package to a scratch copy and compares note and card counts before saving it. The monthly job also compares every media file.
- **Retention:** each job keeps its newest packages on the `anki-backups` volume. An empty collection, or a monthly run that finds no media, fails the job instead of pushing good backups out.
- **Watching it:** "Time since last backup" on the Kubernetes Overview dashboard turns red after 26 hours for the daily job. `AnkiMonthlyBackupNotSucceeding` fires after 32 days for the monthly one.
- **Limit:** the volume is on the same TrueNAS pool as the sync server, so this does not cover losing the pool.

## Back up now

Run this before a large change. To include images and audio, use `cronjob/anki-backup-monthly` and a 30 minute timeout.

```sh
kubectl -n anki create job --from=cronjob/anki-backup anki-backup-manual
kubectl -n anki wait --for=condition=Complete job/anki-backup-manual --timeout=5m
kubectl -n anki logs job/anki-backup-manual   # Saved collection-<time>.colpkg (<size> bytes)
kubectl -n anki delete job anki-backup-manual
```

## Restore

1. Copy a backup out:
   ```sh
   kubectl apply -f services/anki/anki-backup/reader-pod.yaml
   kubectl -n anki wait --for=condition=Ready pod/anki-backup-reader
   kubectl -n anki exec anki-backup-reader -- ls -lR /backup
   kubectl -n anki cp anki-backup-reader:backup/collection-<time>.colpkg ./restore.colpkg   # or backup/monthly/...
   kubectl -n anki delete pod anki-backup-reader   # the next backup needs the volume
   ```
2. Choose how to restore it in Anki desktop:
   - **Everything:** File, Import, then pick `restore.colpkg`. This replaces the whole collection, including any reviews since the backup.
   - **Only some notes:** use a new profile, then sync your normal one as usual. Skip steps 3 and 4.
     1. Switch to a new profile and import `restore.colpkg` there.
     2. Export only the notes you want as `.apkg`, with "Include scheduling information" on. Without it, deleted notes come back as new cards.
     3. Switch to your normal profile and import the `.apkg`, with "Import any learning progress" on and "Update notes" set to "Always". The default, "If newer", keeps an edited note as it is and shows no error.
3. Sync the desktop. Anki asks which side to keep: choose the upload.
4. Sync each other device and choose the download. anki-mcp downloads the restored collection by itself.
