# anki-backup

Saves a dated package of the Anki collection every day at 05:00 UTC, because a delete made through [anki-mcp](../anki-mcp/README.md) reaches every device.

- **How:** it syncs as one more device, with anki-mcp's session key, and downloads the collection. The server's own volume allows only one pod, so the job can't read it directly.
- **What:** `collection-<UTC time>.colpkg`, Anki's own backup format, with notes, cards, scheduling and review history.
- **Not included:** images and audio. No anki-mcp tool changes them, and every synced device holds a copy.
- **Check:** each run restores the package to a scratch copy and compares note and card counts before saving it.
- **Retention:** the newest 60, on the `anki-backups` volume. An empty collection fails the job instead of pushing good backups out.
- **Watching it:** "Time since last backup" on the Kubernetes Overview dashboard turns red after 26 hours.

## Back up now

Run this before a large change.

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
   kubectl -n anki exec anki-backup-reader -- ls -l /backup
   kubectl -n anki cp anki-backup-reader:backup/collection-<time>.colpkg ./restore.colpkg
   kubectl -n anki delete pod anki-backup-reader   # the next backup needs the volume
   ```
2. Choose how to restore it in Anki desktop:
   - **Everything:** File, Import, then pick `restore.colpkg`. This replaces the whole collection, including any reviews since the backup.
   - **Only some notes:** switch to a new profile and import it there. Export the notes you want as `.apkg`, then import that into your normal profile and sync as usual. Skip the next step.
3. Sync the desktop. Anki asks which side to keep: choose the upload.
4. Sync each other device and choose the download. anki-mcp downloads the restored collection by itself.
