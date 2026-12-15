#!/usr/bin/env sh
# Online WAL-safe SQLite backup with retention cleanup for planfix-bot-assistant.
# Usage:
#   sh scripts/backup-sqlite.sh [DB_PATH] [BACKUP_DIR] [RETENTION_DAYS]
# Environment overrides:
#   DB_PATH, BACKUP_DIR, RETENTION_DAYS

set -eu

DB_PATH="${1:-${DB_PATH:-data/planfix_bot.db}}"
BACKUP_DIR="${2:-${BACKUP_DIR:-backups}}"
RETENTION_DAYS="${3:-${RETENTION_DAYS:-14}}"

if [ ! -f "$DB_PATH" ]; then
    printf 'Error: SQLite database file not found: %s\n' "$DB_PATH" >&2
    exit 1
fi

case "$RETENTION_DAYS" in
    ''|*[!0-9]*)
        printf 'Error: RETENTION_DAYS must be a non-negative integer, got: %s\n' "$RETENTION_DAYS" >&2
        exit 1
        ;;
esac

mkdir -p "$BACKUP_DIR"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST_FILE="${BACKUP_DIR%/}/planfix_bot-${TIMESTAMP}.db"

if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 "$DB_PATH" ".timeout 5000" ".backup '${DEST_FILE}'"
elif command -v python3 >/dev/null 2>&1; then
    python3 - "$DB_PATH" "$DEST_FILE" <<'PY'
import sqlite3
import sys

src_path, dst_path = sys.argv[1], sys.argv[2]
src = sqlite3.connect(src_path, timeout=5.0)
dst = sqlite3.connect(dst_path)
try:
    src.backup(dst)
finally:
    dst.close()
    src.close()
PY
else
    printf 'Error: neither sqlite3 nor python3 is available in PATH\n' >&2
    exit 1
fi

if [ ! -s "$DEST_FILE" ]; then
    printf 'Error: backup file is empty: %s\n' "$DEST_FILE" >&2
    exit 1
fi

if [ "$RETENTION_DAYS" -gt 0 ]; then
    find "$BACKUP_DIR" -maxdepth 1 -type f -name 'planfix_bot-*.db' -mtime "+${RETENTION_DAYS}" -delete
fi

printf 'Backup created: %s\n' "$DEST_FILE"
