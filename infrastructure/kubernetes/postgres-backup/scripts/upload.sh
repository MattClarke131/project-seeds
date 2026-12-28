#!/bin/sh
# Upload the dump in $WORK, verify it, then prune old runs. Any failure exits before pruning.
set -eu

WORK=${WORK:-/work}
KEEP_DAILY=${KEEP_DAILY:-7}
KEEP_WEEKLY=${KEEP_WEEKLY:-4}
# Pruning younger runs would hit the bucket lock, which must be shorter than this.
MIN_AGE_DAYS=7

RCLONE_CONFIG_DUMPS_PASSWORD=$(printf '%s' "$ENCRYPTION_PASSPHRASE" | rclone obscure -)
export RCLONE_CONFIG_DUMPS_PASSWORD

root="dumps:$CLUSTER"
run=$(ls "$WORK")
cutoff=$(date -u -d "@$(($(date +%s) - MIN_AGE_DAYS * 86400))" +%Y%m%d)

# 2026-12-27T052000Z -> 20261227
day() { echo "${1%%T*}" | tr -d -; }

# Runs with a COMPLETE marker, newest first.
complete_runs() {
  files=$(rclone lsf -R --files-only --include "/$1/*/COMPLETE" "$root")
  echo "$files" | cut -d/ -f2 | sort -r
}

store() {
  rclone copy "$WORK/$run" "$root/$1/$run"
  # Reads the files back and compares every byte.
  rclone check --download "$WORK/$run" "$root/$1/$run"
  echo ok | rclone rcat "$root/$1/$run/COMPLETE"
  echo "stored $1/$run"
}

# Delete runs that are neither in the newest $2 complete runs nor younger than the cutoff.
prune() {
  keep=$(complete_runs "$1" | head -n "$2")
  if [ -z "$keep" ]; then
    echo "no complete $1 runs found, refusing to prune" >&2
    exit 1
  fi
  dirs=$(rclone lsf --dirs-only "$root/$1")
  for old in $dirs; do
    old=${old%/}
    if echo "$keep" | grep -Fxq -e "$old" || [ "$(day "$old")" -gt "$cutoff" ]; then
      continue
    fi
    rclone purge "$root/$1/$old"
    echo "pruned $1/$old"
  done
}

store daily

# Based on age, not weekday, so a failed Sunday doesn't skip a week.
newest_weekly=$(complete_runs weekly | head -n 1)
if [ -z "$newest_weekly" ] || [ "$(day "$newest_weekly")" -le "$cutoff" ]; then
  store weekly
fi

prune daily "$KEEP_DAILY"
prune weekly "$KEEP_WEEKLY"
