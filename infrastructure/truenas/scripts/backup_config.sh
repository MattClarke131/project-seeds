#!/bin/bash
# Backs up the TrueNAS config to R2, encrypted to a public key. Setup and restore are in ../README.md.
set -euo pipefail
umask 077

BUCKET=labmatt-sleipnir-backup
CREDENTIAL=sleipnir-backup
KEEP_DAILY=31
KEEP_MONTHLY=12
# Must be longer than the bucket's 30-day lock, or pruning fails.
MIN_AGE_DAYS=31

HERE=$(dirname "$(realpath "$0")")
PUBLIC_KEY=$HERE/config-backup.pub.asc

# /run is in memory, so the unencrypted copy never reaches a disk.
WORK=$(mktemp -d /run/config-backup.XXXXXX)
trap 'rm -rf "$WORK"' EXIT

# TrueNAS keeps the R2 key encrypted in its own database.
credential=$(midclt call cloudsync.credentials.query "[[\"name\", \"=\", \"$CREDENTIAL\"]]")
field() {
  jq -er ".[0].provider.$1 | select(length > 0)" <<< "$credential" ||
    { echo "cloud credential '$CREDENTIAL' has no $1" >&2; return 1; }
}
RCLONE_CONFIG_R2_ACCESS_KEY_ID=$(field access_key_id)
RCLONE_CONFIG_R2_SECRET_ACCESS_KEY=$(field secret_access_key)
RCLONE_CONFIG_R2_ENDPOINT=$(field endpoint)
export RCLONE_CONFIG_R2_ACCESS_KEY_ID RCLONE_CONFIG_R2_SECRET_ACCESS_KEY RCLONE_CONFIG_R2_ENDPOINT
export RCLONE_CONFIG_R2_TYPE=s3 RCLONE_CONFIG_R2_PROVIDER=Cloudflare RCLONE_CONFIG_R2_REGION=auto
# The key can't list or create buckets.
export RCLONE_CONFIG_R2_NO_CHECK_BUCKET=true RCLONE_CONFIG=/dev/null

# File names must match what TrueNAS writes, so its own restore screen accepts the archive.
mkdir "$WORK/config" "$WORK/gnupg"
# TrueNAS may be writing to the database, so wait for its lock.
sqlite3 -cmd '.timeout 30000' /data/freenas-v1.db ".backup '$WORK/config/freenas-v1.db'"
[ "$(sqlite3 "$WORK/config/freenas-v1.db" 'PRAGMA integrity_check')" = ok ]
cp /data/pwenc_secret "$WORK/config/pwenc_secret"
[ -s "$WORK/config/pwenc_secret" ]
# A restore deletes SSH keys that the archive leaves out.
for user in admin truenas_admin root; do
  home=/home/$user
  [ "$user" = root ] && home=/root
  if [ -f "$home/.ssh/authorized_keys" ]; then
    cp "$home/.ssh/authorized_keys" "$WORK/config/${user}_authorized_keys"
  fi
done

encrypted=$WORK/config.tar.gpg
(cd "$WORK/config" && tar -cf - -- *) |
  gpg --homedir "$WORK/gnupg" --batch --quiet --no-autostart --trust-model always \
    --recipient-file "$PUBLIC_KEY" --output "$encrypted" --encrypt

store() {
  rclone copyto "$encrypted" "r2:$BUCKET/$1"
  rclone cat "r2:$BUCKET/$1" | cmp - "$encrypted"
  echo "stored $1"
}

# Delete copies that are neither among the newest $2 nor young enough to be locked.
prune() {
  local cutoff old
  cutoff=$(date -u -d "$MIN_AGE_DAYS days ago" +%Y-%m-%dT%H%M%SZ)
  rclone lsf --files-only "r2:$BUCKET/$1" | sort -r | tail -n "+$(($2 + 1))" > "$WORK/old"
  while read -r old; do
    if [[ $old < $cutoff ]]; then
      rclone deletefile "r2:$BUCKET/$1/$old"
      echo "pruned $1/$old"
    fi
  done < "$WORK/old"
}

now=$(date -u +%Y-%m-%dT%H%M%SZ)
store "daily/$now.tar.gpg"

# Checks the bucket instead of the date, so a failed run on the 1st doesn't skip a month.
rclone lsf --files-only "r2:$BUCKET/" --recursive --include "/monthly/${now:0:7}-*" > "$WORK/this-month"
[ -s "$WORK/this-month" ] || store "monthly/$now.tar.gpg"

prune daily "$KEEP_DAILY"
prune monthly "$KEEP_MONTHLY"

# send_zpool_metrics.sh reports this time every minute.
date +%s > "$HERE/.config-backup-last-success.new"
mv "$HERE/.config-backup-last-success.new" "$HERE/.config-backup-last-success"
