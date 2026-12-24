#!/bin/bash
# Pushes per-disk SMART health that netdata's exporter doesn't send, via graphite plaintext.
# Tagged by serial, not sdX: device names change on reboot, which would split a disk's history.

TARGET_HOST=10.0.10.61
TARGET_PORT=2003

for dev in $(lsblk -dno NAME,TYPE | awk '$2 == "disk" && $1 ~ /^sd/ {print $1}'); do
  # smartctl's exit code is a status bitmask, non-zero even on readable disks, so jq decides instead.
  smartctl -i -H -A -j "/dev/$dev" | jq -r --arg now "$(date +%s)" '
    {"5": "reallocated_sectors", "187": "reported_uncorrectable", "197": "pending_sectors",
     "198": "offline_uncorrectable", "199": "crc_errors"} as $names
    | (.serial_number // empty) as $serial
    | ((.model_name // "unknown") | gsub("[^A-Za-z0-9_-]"; "_")) as $model
    | [ (.smart_status.passed | select(. != null) | ["healthy", (if . then 1 else 0 end)]),
        (.power_on_time.hours | select(. != null) | ["power_on_hours", .]),
        (.temperature.current | select(. != null) | ["temperature_celsius", .]),
        (.ata_smart_attributes.table[]?
          | if .id == 177 then ["life_used_percent", 100 - .value]
            elif $names[.id | tostring] then [$names[.id | tostring], .raw.value]
            else empty end)
      ][]
    | "scale.truenas.smart.\(.[0]);host=sleipnir;model=\($model);serial=\($serial) \(.[1]) \($now)"
  '
done | nc -w1 "$TARGET_HOST" "$TARGET_PORT"
