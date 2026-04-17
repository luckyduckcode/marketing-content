#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT_DIR/workspace/logs"
LOG_FILE="$LOG_DIR/process-events.log"
LOCK_FILE="$LOG_DIR/process-events.lock"
SOURCE_NAME="${1:-unknown}"
EVENT_NAME="${2:-event}"
MESSAGE="${3:-}"

mkdir -p "$LOG_DIR"

exec 9>"$LOCK_FILE"
flock 9
printf '%s | %s | %s | pid=%s | %s\n' \
  "$(date --iso-8601=seconds)" \
  "$SOURCE_NAME" \
  "$EVENT_NAME" \
  "$$" \
  "$MESSAGE" >>"$LOG_FILE"
