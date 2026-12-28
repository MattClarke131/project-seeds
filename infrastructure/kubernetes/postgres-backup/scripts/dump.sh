#!/bin/sh
# Dump every database in one cluster to $WORK/<run>/<database>.dump.
# SKIP_DATABASES is a regex. SKIP_TABLE_DATA lists <database>:<table> pairs dumped without rows.
set -eu

WORK=${WORK:-/work}
run=$(date -u +%Y-%m-%dT%H%M%SZ)
out="$WORK/$run"
mkdir "$out"

databases=$(psql -d postgres -Atc \
  "select datname from pg_database where not datistemplate and datname <> 'postgres' order by 1")

count=0
for db in $databases; do
  if [ -n "${SKIP_DATABASES:-}" ] && echo "$db" | grep -Eq -e "$SKIP_DATABASES"; then
    echo "skip $db"
    continue
  fi

  set --
  for pair in ${SKIP_TABLE_DATA:-}; do
    if [ "${pair%%:*}" = "$db" ]; then
      set -- "$@" "--exclude-table-data=${pair#*:}"
    fi
  done

  pg_dump -d "$db" --format=custom --file="$out/$db.dump" "$@"
  # Fails if the archive is unreadable.
  pg_restore --list "$out/$db.dump" > /dev/null
  echo "dumped $db ($(wc -c < "$out/$db.dump") bytes)"
  count=$((count + 1))
done

if [ "$count" -eq 0 ]; then
  echo "no databases dumped" >&2
  exit 1
fi
