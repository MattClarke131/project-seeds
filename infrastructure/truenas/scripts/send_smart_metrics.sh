#!/bin/bash
# Pushes per-disk SMART error counts that netdata's exporter doesn't send, via graphite plaintext.
# Tagged by serial, not sdX: device names change on reboot, which would split a disk's history.

TARGET_HOST=10.0.10.61
TARGET_PORT=2003

for dev in $(lsblk -dno NAME,TYPE | awk '$2 == "disk" && $1 ~ /^sd/ {print $1}'); do
  # smartctl's exit code is a status bitmask, non-zero even on readable disks, so jq decides instead.
  smartctl -i -A -j "/dev/$dev" | jq -r --arg now "$(date +%s)" '
    {"5": "reallocated_sectors", "187": "reported_uncorrectable",
     "197": "pending_sectors", "198": "offline_uncorrectable"} as $names
    | (.serial_number // empty) as $serial
    | ((.model_name // "unknown") | gsub("[^A-Za-z0-9_-]"; "_")) as $model
    | .ata_smart_attributes.table[]?
    | select($names[.id | tostring])
    | "scale.truenas.smart.\($names[.id | tostring]);serial=\($serial);model=\($model) \(.raw.value) \($now)"
  '
done | nc -w1 "$TARGET_HOST" "$TARGET_PORT"
