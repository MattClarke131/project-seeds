#!/bin/sh
# Check today's snapshot and compress it into $WORK for upload.sh.
set -eu

BACKUP=${BACKUP:-/backup}
WORK=${WORK:-/work}

# Requires today's file, so a failed snapshot job can't pass off an old one as new.
snapshot="$BACKUP/etcd-$(date -u +%F).db"
if [ ! -s "$snapshot" ]; then
  echo "$snapshot is missing or empty" >&2
  exit 1
fi

# etcd ends every snapshot with the SHA-256 of the bytes before it.
size=$(stat -c %s "$snapshot")
if [ "$((size % 512))" -ne 32 ]; then
  echo "$snapshot has no checksum, so it is probably truncated ($size bytes)" >&2
  exit 1
fi
expected=$(tail -c 32 "$snapshot" | hexdump -ve '1/1 "%02x"')
actual=$(head -c "$((size - 32))" "$snapshot" | sha256sum | cut -d' ' -f1)
if [ "$expected" != "$actual" ]; then
  echo "$snapshot does not match its checksum" >&2
  exit 1
fi

run="$WORK/$(date -u +%Y-%m-%dT%H%M%SZ)"
mkdir "$run"
gzip -c "$snapshot" > "$run/etcd.db.gz"
echo "checked $snapshot: $size bytes, $(stat -c %s "$run/etcd.db.gz") compressed"
