#!/bin/sh
# Writes one compressed dump to /backups and removes dumps past the retention period.
# Runs on BACKUP_CRON and from `make backup`. Connection settings come from PG* variables.
#
# Restore: create the roles first (bootstrap-roles.sh), then pg_restore into an empty database.
set -eu
umask 077

dir=/backups
keep_days="${BACKUP_RETENTION_DAYS:-14}"
target="$dir/${PGDATABASE}_$(date -u +%Y%m%dT%H%M%SZ).dump"
partial="$target.partial"
# cron starts in /root, which the postgres user may not read.
cd "$dir"
trap 'rm -f "$partial"' EXIT

pg_dump --format=custom --compress=6 --file="$partial"
# An unreadable archive must not replace good ones.
pg_restore --list "$partial" >/dev/null
mv "$partial" "$target"

# Pruning only happens after a good dump, so failing backups never empty the folder.
find "$dir" -maxdepth 1 -name "${PGDATABASE}_*.dump" -mtime "+$keep_days" -exec rm -f {} \;

echo "Backup written: $target ($(du -h "$target" | cut -f1))"
