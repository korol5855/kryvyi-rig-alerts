#!/bin/sh
set -eu

DATA_DIR="${POWER_DATA_DIR:-/data}"
mkdir -p "$DATA_DIR/backups" "$DATA_DIR/browser" "$DATA_DIR/logs"

export DTEK_DB_PATH="$DATA_DIR/dtek.db"
export KD_DB_PATH="$DATA_DIR/kd.db"
export YASNO_DB_PATH="$DATA_DIR/yasno.db"
export POWER_ADMIN_PASSWORD_FILE="$DATA_DIR/admin_password"
export POWER_BACKUP_DIR="$DATA_DIR/backups"
export POWER_BROWSER_STATE_DIR="$DATA_DIR/browser"
export POWER_LOG_FILE="$DATA_DIR/logs/service.log"
export POWER_SHARED_PROBLEMS_FILE=""
export POWER_SOURCES_FILE="/opt/power-outage-api/sources.json"

# The upstream API requires every data path and worker switch to be explicit.
# The admin password is generated once on the persistent volume and is never
# written to the image or repository.
if [ ! -s "$POWER_ADMIN_PASSWORD_FILE" ]; then
  umask 077
  head -c 36 /dev/urandom | base64 | tr -d '\n' > "$POWER_ADMIN_PASSWORD_FILE"
  printf '\n' >> "$POWER_ADMIN_PASSWORD_FILE"
fi
chmod 0600 "$POWER_ADMIN_PASSWORD_FILE"

# Bind to the host interface provided by Railway. A mounted volume at /data is
# required so SQLite, browser state and backups survive redeploys.
export POWER_API_HOST="${POWER_API_HOST:-0.0.0.0}"
export PORT="${PORT:-8080}"
export POWER_OUTBOUND="${POWER_OUTBOUND:-any}"
export POWER_WEB_ROOT="/opt/power-outage-api"

exec /opt/power-outage-api/bin/dtek-data-api
