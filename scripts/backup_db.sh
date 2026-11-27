#!/bin/bash
# ==============================================================================
# StudMatch PostgreSQL Backup Script with 7-Day Rotation
# ==============================================================================
# Usage:
#   chmod +x scripts/backup_db.sh
#   ./scripts/backup_db.sh
#
# Add to crontab (e.g. daily at 03:00 AM):
#   0 3 * * * /path/to/bot-univer/scripts/backup_db.sh >> /path/to/bot-univer/backups/backup.log 2>&1
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
BACKUP_DIR="$PROJECT_DIR/backups"

mkdir -p "$BACKUP_DIR"

# Safely parse only POSTGRES_USER and POSTGRES_DB from .env (no eval/xargs injection)
read_env_var() {
    local key="$1"
    local env_file="$PROJECT_DIR/.env"
    if [ -f "$env_file" ]; then
        grep -E "^${key}=" "$env_file" | tail -n 1 | cut -d'=' -f2- | tr -d '\r' | sed -e 's/^["'\'']//' -e 's/["'\'']$//'
    fi
}

DB_USER="${POSTGRES_USER:-$(read_env_var POSTGRES_USER)}"
DB_USER="${DB_USER:-studmatch}"
DB_NAME="${POSTGRES_DB:-$(read_env_var POSTGRES_DB)}"
DB_NAME="${DB_NAME:-studmatch}"
CONTAINER_NAME="studmatch-postgres"
BACKUP_CONTAINER_NAME="studmatch-backup"

if docker ps --format '{{.Names}}' | grep -q "^${BACKUP_CONTAINER_NAME}$"; then
    echo "🚀 [StudMatch Backup] Delegating full 3-2-1 backup (DB + Media/MinIO + Off-site) to ${BACKUP_CONTAINER_NAME}..."
    docker exec "$BACKUP_CONTAINER_NAME" python3 -m bot.services.backup_service --once
    exit $?
fi

TIMESTAMP=$(date +"%Y-%m-%d_%H%M%S")
BACKUP_FILE="$BACKUP_DIR/studmatch_backup_${TIMESTAMP}.sql.gz"
TMP_FILE="${BACKUP_FILE}.tmp"
trap 'rm -f "$TMP_FILE"' EXIT

echo "=================================================="
echo "📦 [StudMatch Backup] Starting backup at $(date)..."
echo "Target: $BACKUP_FILE"

# Check if postgres container is running (never use -t with binary stdout!)
if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
    docker exec "$CONTAINER_NAME" pg_dump --clean --if-exists --no-owner --no-privileges -U "$DB_USER" "$DB_NAME" | gzip > "$TMP_FILE"
else
    echo "⚠️ Container $CONTAINER_NAME is not running. Trying via docker compose..."
    cd "$PROJECT_DIR"
    docker compose exec -T postgres pg_dump --clean --if-exists --no-owner --no-privileges -U "$DB_USER" "$DB_NAME" | gzip > "$TMP_FILE"
fi

# Verify archive integrity and non-zero size BEFORE rotating old backups
if [ ! -s "$TMP_FILE" ] || ! gzip -t "$TMP_FILE"; then
    echo "❌ Backup verification failed (empty or corrupted archive): $TMP_FILE"
    exit 1
fi

mv "$TMP_FILE" "$BACKUP_FILE"
FILESIZE=$(du -h "$BACKUP_FILE" | cut -f1)
echo "✅ Backup successfully created and verified: $BACKUP_FILE ($FILESIZE)"

# 7-Day retention policy (only runs after verified backup succeeds)
echo "🧹 Removing backups older than 7 days..."
find "$BACKUP_DIR" -type f -name "studmatch_backup_*.sql.gz" -mtime +7 -delete
echo "✨ Backup rotation complete. Remaining backups in $BACKUP_DIR:"
ls -lh "$BACKUP_DIR"/*.sql.gz 2>/dev/null || echo "No other backups."
echo "=================================================="
