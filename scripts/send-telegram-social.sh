#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACTIVE_PROJECT_DIR="$(bash "$ROOT_DIR/scripts/current-project-dir.sh" || true)"
if [ -n "$ACTIVE_PROJECT_DIR" ]; then
  OUTBOUND_DIR="$ACTIVE_PROJECT_DIR/outbound/social"
  SENT_DIR="$ACTIVE_PROJECT_DIR/outbound/sent"
else
  OUTBOUND_DIR="$ROOT_DIR/workspace/outbound/social"
  SENT_DIR="$ROOT_DIR/workspace/outbound/sent"
fi
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib.sh"
ensure_workspace_layout "$ROOT_DIR"
mkdir -p "$SENT_DIR"

ORIGINAL_TELEGRAM_BOT_TOKEN="${TELEGRAM_BOT_TOKEN-}"
ORIGINAL_TELEGRAM_CHAT_ID="${TELEGRAM_CHAT_ID-}"
ORIGINAL_TELEGRAM_MESSAGE_THREAD_ID="${TELEGRAM_MESSAGE_THREAD_ID-}"

PRINT_ONLY=0
MESSAGE_FILE=""

load_project_env "$ROOT_DIR"

if [ -n "$ORIGINAL_TELEGRAM_BOT_TOKEN" ]; then
  TELEGRAM_BOT_TOKEN="$ORIGINAL_TELEGRAM_BOT_TOKEN"
fi
if [ -n "$ORIGINAL_TELEGRAM_CHAT_ID" ]; then
  TELEGRAM_CHAT_ID="$ORIGINAL_TELEGRAM_CHAT_ID"
fi
if [ -n "$ORIGINAL_TELEGRAM_MESSAGE_THREAD_ID" ]; then
  TELEGRAM_MESSAGE_THREAD_ID="$ORIGINAL_TELEGRAM_MESSAGE_THREAD_ID"
fi

log_event() {
  "$ROOT_DIR/scripts/log-event.sh" "telegram-social" "$1" "$2" >/dev/null 2>&1 || true
}

send_telegram_file() {
  local message_file="${1:?message file required}"
  local response

  if [ -n "${TELEGRAM_MESSAGE_THREAD_ID:-}" ]; then
    response="$(curl -fsS "$API_URL" \
      -d chat_id="$TELEGRAM_CHAT_ID" \
      -d message_thread_id="$TELEGRAM_MESSAGE_THREAD_ID" \
      --data-urlencode text@"$message_file")"
  else
    response="$(curl -fsS "$API_URL" \
      -d chat_id="$TELEGRAM_CHAT_ID" \
      --data-urlencode text@"$message_file")"
  fi

  python3 - "$response" <<'PY'
import json
import sys

response = json.loads(sys.argv[1])
if not response.get("ok"):
    raise SystemExit(response.get("description", "Telegram send failed"))
print(json.dumps(response["result"]))
PY
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --print-only)
      PRINT_ONLY=1
      shift
      ;;
    --file)
      MESSAGE_FILE="${2:?missing file path}"
      shift 2
      ;;
    *)
      echo "usage: send-telegram-social.sh [--print-only] [--file path]" >&2
      exit 1
      ;;
  esac
done

if [ -z "$MESSAGE_FILE" ]; then
  MESSAGE_FILE="$(find "$OUTBOUND_DIR" -maxdepth 1 -type f -name '*-telegram-message.txt' -printf '%T@ %p\n' | sort -n | tail -n 1 | cut -d' ' -f2-)"
fi

if [ -z "$MESSAGE_FILE" ] || [ ! -f "$MESSAGE_FILE" ]; then
  log_event "no_message" "$OUTBOUND_DIR"
  echo "no Telegram message file found in $OUTBOUND_DIR"
  exit 0
fi

if [ "$PRINT_ONLY" -eq 1 ]; then
  cat "$MESSAGE_FILE"
  exit 0
fi

: "${TELEGRAM_BOT_TOKEN:?TELEGRAM_BOT_TOKEN is required}"
: "${TELEGRAM_CHAT_ID:?TELEGRAM_CHAT_ID is required}"

receipt_path="$SENT_DIR/$(basename "$MESSAGE_FILE" .txt)-sent.json"
if [ -f "$receipt_path" ]; then
  log_event "already_sent" "$MESSAGE_FILE"
  echo "already sent: $MESSAGE_FILE"
  exit 0
fi

API_URL="https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage"
telegram_result="$(send_telegram_file "$MESSAGE_FILE")"
message_id="$(python3 - "$telegram_result" <<'PY'
import json
import sys

print(json.loads(sys.argv[1]).get("message_id", ""))
PY
)"

cat >"$receipt_path" <<EOF
{
  "sent_at": "$(date --iso-8601=seconds)",
  "message_file": "$MESSAGE_FILE",
  "chat_id": "$TELEGRAM_CHAT_ID",
  "message_id": "$message_id"
}
EOF
log_event "sent" "$MESSAGE_FILE"
