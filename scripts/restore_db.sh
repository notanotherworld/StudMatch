#!/bin/bash
# ==============================================================================
# StudMatch PostgreSQL Restore Script
# ==============================================================================
# Usage:
#   ./scripts/restore_db.sh backups/studmatch_backup_2026-09-07_030000.sql.gz
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

if [ "${1:-}" = "" ]; then
    echo "❌ Usage: $0 <path_to_backup.sql.gz[.enc]>"
    echo "Available backups in backups/:"
    ls -lh "$PROJECT_DIR/backups"/studmatch_db_*.sql.gz* "$PROJECT_DIR/backups"/studmatch_backup_*.sql.gz* 2>/dev/null || echo "No backups found."
    exit 1
fi

BACKUP_FILE="$1"
if [ ! -f "$BACKUP_FILE" ]; then
    echo "❌ Backup file not found: $BACKUP_FILE"
    exit 1
fi

# Safely parse variables from .env
read_env_var() {
    local key="$1"
    local env_file="$PROJECT_DIR/.env"
    if [ -f "$env_file" ]; then
        grep -E "^${key}=" "$env_file" | tail -n 1 | cut -d'=' -f2- | tr -d '\r' | sed -e 's/^["'\'']//' -e 's/["'\'']$//'
    fi
}

DECRYPTED_TMP=""
SERVICES_STOPPED=false
cleanup() {
    if [ -n "$DECRYPTED_TMP" ] && [ -f "$DECRYPTED_TMP" ]; then
        rm -f "$DECRYPTED_TMP" || true
    fi
    if [ "$SERVICES_STOPPED" = "true" ]; then
        echo "▶️ Starting web, bot, and backup services back up..."
        cd "$PROJECT_DIR" && docker compose start web bot backup || true
    fi
}
trap cleanup EXIT

SOURCE_GZ="$BACKUP_FILE"
if [[ "$BACKUP_FILE" == *.enc ]]; then
    ENC_KEY="${BACKUP_ENCRYPTION_KEY:-$(read_env_var BACKUP_ENCRYPTION_KEY)}"
    if [ -z "$ENC_KEY" ]; then
        read -r -s -p "🔐 Enter BACKUP_ENCRYPTION_KEY: " ENC_KEY
        echo
    fi
    if [ -z "$ENC_KEY" ]; then
        echo "❌ BACKUP_ENCRYPTION_KEY is required to decrypt $BACKUP_FILE"
        exit 1
    fi
    DECRYPTED_TMP="$(mktemp /tmp/studmatch_restore_XXXXXX.sql.gz)"
    echo "🔓 Decrypting $BACKUP_FILE..."
    BACKUP_ENC_PASS="$ENC_KEY" openssl enc -d -aes-256-cbc -pbkdf2 -iter 100000 -in "$BACKUP_FILE" -out "$DECRYPTED_TMP" -pass env:BACKUP_ENC_PASS
    SOURCE_GZ="$DECRYPTED_TMP"
fi

if ! gzip -t "$SOURCE_GZ"; then
    echo "❌ Backup archive is corrupted: $BACKUP_FILE"
    exit 1
fi

DB_USER="${POSTGRES_USER:-$(read_env_var POSTGRES_USER)}"
DB_USER="${DB_USER:-studmatch}"
DB_NAME="${POSTGRES_DB:-$(read_env_var POSTGRES_DB)}"
DB_NAME="${DB_NAME:-studmatch}"
CONTAINER_NAME="studmatch-postgres"

echo "=================================================="
echo "⚠️ WARNING: You are about to restore database '$DB_NAME' from:"
echo "   $BACKUP_FILE"
echo "All current data will be overwritten!"
echo "=================================================="
read -r -p "Are you sure you want to proceed? (yes/no): " CONFIRM

if [ "$CONFIRM" != "yes" ]; then
    echo "Restore cancelled."
    exit 0
fi

cd "$PROJECT_DIR"
echo "⏸ Stopping web, bot, and backup services to avoid active DB locks..."
docker compose stop web bot backup || true
SERVICES_STOPPED=true

echo "🔄 Restoring database..."
# Older pg_dump 17 archives: PostgreSQL 15 lacks this SET. Preserve COPY rows.
gunzip -c "$SOURCE_GZ" | LC_ALL=C sed '1,25{/^SET transaction_timeout = 0;$/d;}' | docker exec -i "$CONTAINER_NAME" psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$DB_NAME"

echo "✅ Database successfully restored from $BACKUP_FILE"
echo "=================================================="
