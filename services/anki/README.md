# Anki sync server

Syncs Anki desktop, AnkiDroid and AnkiMobile at https://anki.labmatt.com/. There is no web review.

- **Exposure:** LAN and tailnet only, through the internal Gateway. There is no Pangolin blueprint.
- **Image:** built from `images/anki-sync-server` and published to GHCR by GitHub Actions.
- **AI access:** [anki-mcp](anki-mcp/README.md) syncs the same collection, with a key derived from this login. Recreate that key if you change the password.
- **State:** the `anki-data` PVC. [anki-backup](anki-backup/README.md) saves the collection daily, without images and audio. Every synced device holds a full copy.

## Secret

Live-only. The value is `name:password`. These commands are for zsh. Use a password you use nowhere else.

```sh
kubectl create namespace anki --dry-run=client -o yaml | kubectl apply -f -
read -r "NAME?Sync username: "
read -rs "PW?Sync password: "; echo
printf '%s:%s' "$NAME" "$PW" | kubectl create secret generic anki-sync-secret \
  --namespace anki --from-file=user1=/dev/stdin
unset NAME PW
```

## Client setup

Export a backup of your collection first: the first sync may replace one side with the other.

- **Desktop:** Preferences, Syncing, self-hosted sync server.
- **AnkiDroid:** Settings, Sync, Custom sync server.
- **AnkiMobile:** Settings, Syncing, custom server.

Set the URL to `https://anki.labmatt.com/`, then log in with the name and password above.

## Upgrades

1. Merge Renovate's PR that bumps `ANKI_VERSION`. Actions publishes the new image.
2. Merge Renovate's follow-up PR that bumps the image in `deployment.yaml`.

Clients much newer than the server may fail to sync.
