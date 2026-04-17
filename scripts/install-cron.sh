#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CRON_FILE="$(mktemp)"
trap 'rm -f "$CRON_FILE"' EXIT

cat >"$CRON_FILE" <<EOF
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# Marketing assembly line (event-driven)
# Telegram commands trigger pipeline and stage runs on demand.
# Cron only polls Telegram and delivers any newly generated outbound files.
*/2 * * * 1-5 $ROOT_DIR/scripts/process-telegram-approvals.sh >> $ROOT_DIR/workspace/logs/telegram-approvals.log 2>&1
*/2 * * * 1-5 $ROOT_DIR/scripts/send-telegram-approvals.sh >> $ROOT_DIR/workspace/logs/telegram-approvals.log 2>&1
*/2 * * * 1-5 $ROOT_DIR/scripts/send-telegram-social.sh >> $ROOT_DIR/workspace/logs/telegram-social.log 2>&1
*/2 * * * 1-5 $ROOT_DIR/scripts/send-telegram-bundle.sh >> $ROOT_DIR/workspace/logs/telegram-bundle.log 2>&1
EOF

mkdir -p "$ROOT_DIR/workspace/logs"
crontab "$CRON_FILE"
echo "installed marketing assembly line crontab"
