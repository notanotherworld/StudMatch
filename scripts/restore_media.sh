#!/bin/bash
# ==============================================================================
# StudMatch Media & MinIO Restore Script
# ==============================================================================
# Usage:
#   ./scripts/restore_media.sh backups/studmatch_media_2026-11-27_030000.tar.gz.enc
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

if [ "${1:-}" = "" ]; then
    echo "❌ Usage: $0 <path_to_media_archive.tar.gz[.enc]>"
    echo "Available media backups in backups/:"
    ls -lh "$PROJECT_DIR/backups"/studmatch_media_*.tar.gz* 2>/dev/null || echo "No media backups found."
    exit 1
fi

ARCHIVE_FILE="$1"
if [ ! -f "$ARCHIVE_FILE" ]; then
    echo "❌ Media archive not found: $ARCHIVE_FILE"
    exit 1
fi

echo "=================================================="
echo "⚠️ WARNING: You are about to restore uploads/, private resumes and MinIO objects from:"
echo "   $ARCHIVE_FILE"
echo "Existing files with matching names will be overwritten!"
echo "=================================================="
read -r -p "Are you sure you want to proceed? (yes/no): " CONFIRM

if [ "$CONFIRM" != "yes" ]; then
    echo "Restore cancelled."
    exit 0
fi

ARCHIVE_ABS="$(cd "$(dirname "$ARCHIVE_FILE")" && pwd)/$(basename "$ARCHIVE_FILE")"
STAGED_TMP=""
cleanup() {
    if [ -n "$STAGED_TMP" ] && [ -f "$STAGED_TMP" ]; then
        rm -f "$STAGED_TMP" || true
    fi
}
trap cleanup EXIT

cd "$PROJECT_DIR"
mkdir -p "$PROJECT_DIR/backups" "$PROJECT_DIR/web/static/uploads" "$PROJECT_DIR/uploads/resumes"

if [[ "$ARCHIVE_ABS" == "$PROJECT_DIR/"* ]]; then
    REL_PATH="${ARCHIVE_ABS#"$PROJECT_DIR/"}"
    CONTAINER_ARCHIVE="/app/$REL_PATH"
else
    STAGED_NAME=".restore_media_tmp_$$_$(basename "$ARCHIVE_ABS")"
    STAGED_TMP="$PROJECT_DIR/backups/$STAGED_NAME"
    cp "$ARCHIVE_ABS" "$STAGED_TMP"
    CONTAINER_ARCHIVE="/app/backups/$STAGED_NAME"
fi

if docker ps --format '{{.Names}}' | grep -q "^studmatch-backup$"; then
    docker exec studmatch-backup python3 -m bot.services.backup_service --restore-media "$CONTAINER_ARCHIVE"
else
    docker compose run --rm backup python3 -m bot.services.backup_service --restore-media "$CONTAINER_ARCHIVE"
fi

echo "✅ Media & MinIO successfully restored from $ARCHIVE_FILE"
echo "=================================================="
