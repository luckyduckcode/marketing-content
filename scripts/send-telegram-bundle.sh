#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACTIVE_PROJECT_DIR="$(bash "$ROOT_DIR/scripts/current-project-dir.sh" || true)"
if [ -n "$ACTIVE_PROJECT_DIR" ]; then
  OUTBOUND_DIR="$ACTIVE_PROJECT_DIR/outbound/campaign-bundles"
  SENT_DIR="$ACTIVE_PROJECT_DIR/outbound/sent"
else
  OUTBOUND_DIR="$ROOT_DIR/workspace/outbound/campaign-bundles"
  SENT_DIR="$ROOT_DIR/workspace/outbound/sent"
fi
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib.sh"
ensure_workspace_layout "$ROOT_DIR"
mkdir -p "$SENT_DIR"

ORIGINAL_TELEGRAM_BOT_TOKEN="${TELEGRAM_BOT_TOKEN-}"
ORIGINAL_TELEGRAM_CHAT_ID="${TELEGRAM_CHAT_ID-}"
ORIGINAL_TELEGRAM_MESSAGE_THREAD_ID="${TELEGRAM_MESSAGE_THREAD_ID-}"

BUNDLE_FILE=""
MAX_DOCUMENT_BYTES="${PICOCLAW_TELEGRAM_DOCUMENT_MAX_BYTES:-40000000}"
INCLUDE_SOURCE_MEDIA="${PICOCLAW_TELEGRAM_DELIVERY_INCLUDE_SOURCE_MEDIA:-false}"
SEND_DELAY_SECONDS="${PICOCLAW_TELEGRAM_SEND_DELAY_SECONDS:-1}"
PARTS_DIR="$(mktemp -d)"
trap 'rm -rf "$PARTS_DIR"' EXIT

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
  "$ROOT_DIR/scripts/log-event.sh" "telegram-bundle" "$1" "$2" >/dev/null 2>&1 || true
}

json_field() {
  local payload="${1:?payload required}"
  local field_name="${2:?field name required}"
  python3 - "$payload" "$field_name" <<'PY'
import json
import sys

payload = json.loads(sys.argv[1])
field_name = sys.argv[2]
value = payload.get(field_name, "")
if isinstance(value, list):
    for item in value:
        print(item)
else:
    print(value)
PY
}

multipart_delivery_source() {
  local bundle_path="${1:?bundle path required}"
  local media_path=""
  if [[ "$bundle_path" == */campaign-bundles/*-bundle.zip ]]; then
    media_path="${bundle_path/\/campaign-bundles\//\/media-packages\/}"
    media_path="${media_path%-bundle.zip}-media.zip"
  fi
  if [ -n "$media_path" ] && [ -f "$media_path" ]; then
    printf '%s\n' "$media_path"
    return 0
  fi
  printf '%s\n' "$bundle_path"
}

send_bundle() {
  local bundle_path="${1:?bundle path required}"
  local caption="${2:?caption required}"
  local api_url="https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendDocument"
  local response
  local http_status
  local curl_output

  if [ -n "${TELEGRAM_MESSAGE_THREAD_ID:-}" ]; then
    curl_output="$(curl -sS -w '\n%{http_code}' "$api_url" \
      -F chat_id="$TELEGRAM_CHAT_ID" \
      -F message_thread_id="$TELEGRAM_MESSAGE_THREAD_ID" \
      -F caption="$caption" \
      -F document=@"$bundle_path")"
  else
    curl_output="$(curl -sS -w '\n%{http_code}' "$api_url" \
      -F chat_id="$TELEGRAM_CHAT_ID" \
      -F caption="$caption" \
      -F document=@"$bundle_path")"
  fi

  http_status="$(printf '%s\n' "$curl_output" | tail -n 1)"
  response="$(printf '%s\n' "$curl_output" | sed '$d')"
  if [ "$http_status" -lt 200 ] || [ "$http_status" -ge 300 ]; then
    python3 - "$http_status" "$response" <<'PY'
import json
import sys

http_status = sys.argv[1]
response = sys.argv[2]
description = response
try:
    payload = json.loads(response)
    description = payload.get("description", response)
except json.JSONDecodeError:
    pass
raise SystemExit(f"Telegram document send failed ({http_status}): {description}")
PY
  fi

  python3 - "$response" <<'PY'
import json
import sys

response = json.loads(sys.argv[1])
if not response.get("ok"):
    raise SystemExit(response.get("description", "Telegram document send failed"))
print(json.dumps(response["result"]))
PY
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --file)
      BUNDLE_FILE="${2:?missing zip path}"
      shift 2
      ;;
    *)
      echo "usage: send-telegram-bundle.sh [--file path]" >&2
      exit 1
      ;;
  esac
done

if [ -z "$BUNDLE_FILE" ]; then
  BUNDLE_FILE="$(find "$OUTBOUND_DIR" -maxdepth 1 -type f -name '*.zip' -printf '%T@ %p\n' | sort -n | tail -n 1 | cut -d' ' -f2-)"
fi

if [ -z "$BUNDLE_FILE" ] || [ ! -f "$BUNDLE_FILE" ]; then
  log_event "no_bundle" "$OUTBOUND_DIR"
  echo "no Telegram bundle zip found in $OUTBOUND_DIR"
  exit 0
fi

: "${TELEGRAM_BOT_TOKEN:?TELEGRAM_BOT_TOKEN is required}"
: "${TELEGRAM_CHAT_ID:?TELEGRAM_CHAT_ID is required}"

receipt_path="$SENT_DIR/$(basename "$BUNDLE_FILE" .zip)-bundle-sent.json"
DELIVERY_SOURCE_FILE="$BUNDLE_FILE"
DELIVERY_MODE="direct"
if [ "$(stat -c %s "$BUNDLE_FILE")" -gt "$MAX_DOCUMENT_BYTES" ]; then
  DELIVERY_SOURCE_FILE="$(multipart_delivery_source "$BUNDLE_FILE")"
  if [ "$(stat -c %s "$DELIVERY_SOURCE_FILE")" -gt "$MAX_DOCUMENT_BYTES" ]; then
    DELIVERY_MODE="multipart"
  else
    DELIVERY_MODE="direct"
  fi
fi
if [ -f "$receipt_path" ]; then
  if [ "$BUNDLE_FILE" -ot "$receipt_path" ] && [ "$DELIVERY_SOURCE_FILE" -ot "$receipt_path" ]; then
    log_event "already_sent" "$BUNDLE_FILE"
    echo "already sent: $BUNDLE_FILE"
    exit 0
  fi
fi

caption_label="Campaign bundle"
if [ "$DELIVERY_SOURCE_FILE" != "$BUNDLE_FILE" ]; then
  caption_label="Visual deliverable"
fi

part_files=()
if [ "$DELIVERY_MODE" = "multipart" ]; then
  helper_args=(
    python3
    "$ROOT_DIR/scripts/telegram_bundle_delivery.py"
    --source-zip "$DELIVERY_SOURCE_FILE"
    --output-dir "$PARTS_DIR"
    --part-prefix "$(basename "$DELIVERY_SOURCE_FILE" .zip)"
    --max-bytes "$MAX_DOCUMENT_BYTES"
  )
  if [ "$INCLUDE_SOURCE_MEDIA" = "true" ]; then
    helper_args+=(--include-source-media)
  fi
  helper_output="$("${helper_args[@]}")"
  mapfile -t part_files < <(json_field "$helper_output" "part_files")
else
  part_files=("$DELIVERY_SOURCE_FILE")
fi

message_ids=()
part_count="${#part_files[@]}"
for index in "${!part_files[@]}"; do
  part_number=$((index + 1))
  part_file="${part_files[$index]}"
  part_caption="$caption_label for $(basename "$DELIVERY_SOURCE_FILE" .zip)"
  if [ "$part_count" -gt 1 ]; then
    part_caption="$part_caption (part $part_number/$part_count)"
  fi
  telegram_result="$(send_bundle "$part_file" "$part_caption")"
  message_id="$(json_field "$telegram_result" "message_id" | head -n 1)"
  message_ids+=("$message_id")
  log_event "sent_part" "$part_file"
  if [ "$part_number" -lt "$part_count" ] && [ "$SEND_DELAY_SECONDS" -gt 0 ] 2>/dev/null; then
    sleep "$SEND_DELAY_SECONDS"
  fi
done

part_files_payload="$(printf '%s\n' "${part_files[@]}")"
message_ids_payload="$(printf '%s\n' "${message_ids[@]}")"
PART_FILES_PAYLOAD="$part_files_payload" MESSAGE_IDS_PAYLOAD="$message_ids_payload" python3 - "$receipt_path" "$BUNDLE_FILE" "$DELIVERY_SOURCE_FILE" "$TELEGRAM_CHAT_ID" "$DELIVERY_MODE" <<'PY'
import json
import os
import sys
from datetime import datetime, timezone

receipt_path, bundle_file, delivery_source_file, chat_id, delivery_mode = sys.argv[1:6]
part_files = [line for line in os.environ.get("PART_FILES_PAYLOAD", "").splitlines() if line]
message_ids = [line for line in os.environ.get("MESSAGE_IDS_PAYLOAD", "").splitlines() if line]

payload = {
    "sent_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    "bundle_file": bundle_file,
    "delivery_source_file": delivery_source_file,
    "chat_id": chat_id,
    "delivery_mode": delivery_mode,
    "part_files": part_files,
    "message_ids": message_ids,
}
if len(message_ids) == 1:
    payload["message_id"] = message_ids[0]

with open(receipt_path, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=2)
    handle.write("\n")
PY

if [ "$DELIVERY_MODE" = "multipart" ]; then
  log_event "sent_multipart" "$DELIVERY_SOURCE_FILE"
else
  log_event "sent" "$DELIVERY_SOURCE_FILE"
fi
