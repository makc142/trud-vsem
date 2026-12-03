#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
STAMP="$(date -u +%Y-%m-%d_%H-%M-%S_UTC)"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
umask 077

DB_BACKUP="$BACKUP_DIR/trud-vsem_db_$STAMP.dump"
MEDIA_BACKUP="$BACKUP_DIR/trud-vsem_media_$STAMP.tar.gz"

echo "Creating PostgreSQL backup..."
docker compose exec -T db sh -lc \
  'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > "$DB_BACKUP"

test -s "$DB_BACKUP"
docker compose exec -T db pg_restore --list < "$DB_BACKUP" >/dev/null

echo "Creating media backup..."
docker compose exec -T web tar -C /app -czf - media > "$MEDIA_BACKUP"
test -s "$MEDIA_BACKUP"
tar -tzf "$MEDIA_BACKUP" >/dev/null

find "$BACKUP_DIR" -type f \
  \( -name 'trud-vsem_db_*.dump' -o -name 'trud-vsem_media_*.tar.gz' \) \
  -mtime "+$RETENTION_DAYS" -delete

echo "Backup completed:"
echo "$DB_BACKUP"
echo "$MEDIA_BACKUP"
