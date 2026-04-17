#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_DIR="$ROOT_DIR/workspace/telegram"
INTAKE_DIR="$ROOT_DIR/workspace/intake"
COMMANDS_DIR="$STATE_DIR/commands"
PENDING_DIR="$COMMANDS_DIR/pending"
PROCESSED_DIR="$COMMANDS_DIR/processed"
OFFSET_FILE="$STATE_DIR/update-offset.txt"
LOCK_FILE="$STATE_DIR/process.lock"
ACTIVE_PROJECT_DIR="$(bash "$ROOT_DIR/scripts/current-project-dir.sh" || true)"
APPROVALS_DIR="${ACTIVE_PROJECT_DIR:+$ACTIVE_PROJECT_DIR/approvals}"
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib.sh"
if [ -z "$APPROVALS_DIR" ]; then
  APPROVALS_DIR="$ROOT_DIR/workspace/approvals"
fi
ensure_workspace_layout "$ROOT_DIR"
mkdir -p "$STATE_DIR" "$APPROVALS_DIR" "$INTAKE_DIR" "$PENDING_DIR" "$PROCESSED_DIR" "$ROOT_DIR/workspace/logs"

ORIGINAL_TELEGRAM_BOT_TOKEN="${TELEGRAM_BOT_TOKEN-}"
ORIGINAL_TELEGRAM_CHAT_ID="${TELEGRAM_CHAT_ID-}"
ORIGINAL_TELEGRAM_MESSAGE_THREAD_ID="${TELEGRAM_MESSAGE_THREAD_ID-}"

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

: "${TELEGRAM_BOT_TOKEN:?TELEGRAM_BOT_TOKEN is required}"
: "${TELEGRAM_CHAT_ID:?TELEGRAM_CHAT_ID is required}"

log_event() {
  "$ROOT_DIR/scripts/log-event.sh" "telegram-processor" "$1" "$2" >/dev/null 2>&1 || true
}

send_telegram_message() {
  local text="${1:?message text required}"
  local api_url="https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage"
  local response

  if [ -n "${TELEGRAM_MESSAGE_THREAD_ID:-}" ]; then
    response="$(curl -fsS "$api_url" \
      -d chat_id="$TELEGRAM_CHAT_ID" \
      -d message_thread_id="$TELEGRAM_MESSAGE_THREAD_ID" \
      --data-urlencode text="$text")"
  else
    response="$(curl -fsS "$api_url" \
      -d chat_id="$TELEGRAM_CHAT_ID" \
      --data-urlencode text="$text")"
  fi

  python3 - "$response" <<'PY'
import json
import sys

response = json.loads(sys.argv[1])
if not response.get("ok"):
    raise SystemExit(response.get("description", "Telegram send failed"))
PY
}

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  log_event "processor_locked" "already running"
  echo "telegram processor already running"
  exit 0
fi

OFFSET=""
if [ -f "$OFFSET_FILE" ]; then
  OFFSET="$(cat "$OFFSET_FILE")"
fi

API_URL="https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getUpdates"
RESPONSE_FILE="$(mktemp)"
NEXT_OFFSET_FILE="$(mktemp)"
trap 'rm -f "$RESPONSE_FILE" "$NEXT_OFFSET_FILE"' EXIT

if [ -n "$OFFSET" ]; then
  curl -fsS "$API_URL" -d offset="$OFFSET" -d timeout=1 >"$RESPONSE_FILE"
else
  curl -fsS "$API_URL" -d timeout=1 >"$RESPONSE_FILE"
fi

python3 - "$RESPONSE_FILE" "$APPROVALS_DIR" "$TELEGRAM_CHAT_ID" "$NEXT_OFFSET_FILE" "$PENDING_DIR" "$ROOT_DIR/workspace/logs/process-events.log" <<'PY'
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

response_path = Path(sys.argv[1])
approvals_dir = Path(sys.argv[2])
expected_chat_id = str(sys.argv[3])
next_offset_path = Path(sys.argv[4])
pending_dir = Path(sys.argv[5])
process_log = Path(sys.argv[6])

def log_event(source: str, event: str, message: str) -> None:
    process_log.parent.mkdir(parents=True, exist_ok=True)
    with process_log.open("a", encoding="utf-8") as handle:
        handle.write(
            f"{datetime.now(timezone.utc).isoformat()} | {source} | {event} | pid=python | {message}\n"
        )

payload = json.loads(response_path.read_text())
updates = payload.get("result", [])
max_update_id = None
approval_pattern = re.compile(
    r"^/(approve|reject|changes)(?:@\w+)?\s+([a-z0-9-]+)(?:\s+(.*))?$",
    re.IGNORECASE,
)
run_pattern = re.compile(
    r"^/run(?:@\w+)?\s+(pipeline|master-coordinator|strategy-research|ideation-planning|content-creation|review-optimization|approval-scheduling|publishing-distribution|engagement-community|analytics-iteration|content-scaling)(?:\s+(.*))?$",
    re.IGNORECASE,
)
market_with_description_pattern = re.compile(
    r'^/market(?:@\w+)?\s+["“]([^"”]+)["”]\s+\((.+)\)$',
    re.IGNORECASE | re.DOTALL,
)
market_pattern = re.compile(r"^/market(?:@\w+)?\s+(.+)$", re.IGNORECASE | re.DOTALL)
bare_market_pattern = re.compile(r"^/market(?:@\w+)?$", re.IGNORECASE)
help_pattern = re.compile(r"^/help(?:@\w+)?$", re.IGNORECASE)

for update in updates:
    update_id = update.get("update_id")
    if update_id is not None:
        max_update_id = max(max_update_id or update_id, update_id)

    message = update.get("message") or update.get("edited_message") or {}
    chat = message.get("chat", {})
    if str(chat.get("id", "")) != expected_chat_id:
        continue

    text = (message.get("text") or "").strip()
    if not text:
        continue

    approval_match = approval_pattern.match(text)
    if approval_match:
        action, stage_id, comments = approval_match.groups()
        approval_path = approvals_dir / f"{stage_id}-approval.json"
        if not approval_path.exists():
            continue

        approval = json.loads(approval_path.read_text())
        reviewer = (
            message.get("from", {}).get("username")
            or message.get("from", {}).get("first_name")
            or str(message.get("from", {}).get("id", "telegram-user"))
        )
        status_map = {
            "approve": "approved",
            "reject": "rejected",
            "changes": "changes_requested",
        }
        status = status_map[action.lower()]
        approval["status"] = status
        approval["decision"] = status
        approval["reviewer"] = reviewer
        approval["comments"] = comments or ""
        approval["updated_at"] = datetime.now(timezone.utc).isoformat()
        approval_path.write_text(json.dumps(approval, indent=2) + "\n")
        log_event("telegram-processor", "approval_updated", f"{stage_id} -> {status}")
        continue

    run_match = run_pattern.match(text)
    if run_match:
        target, comments = run_match.groups()
        command_payload = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "command": "run",
            "target": target.lower(),
            "comments": comments or "",
            "chat_id": str(chat.get("id", "")),
            "message_text": text,
        }
        command_path = pending_dir / f"{time.time_ns()}-{target.lower()}.json"
        command_path.write_text(json.dumps(command_payload, indent=2) + "\n")
        log_event("telegram-processor", "run_command_received", target.lower())
        continue

    market_with_description_match = market_with_description_pattern.match(text)
    if market_with_description_match:
        product_name, product_description = [part.strip() for part in market_with_description_match.groups()]
        command_payload = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "command": "market",
            "target": "pipeline",
            "product_name": product_name,
            "product_description": product_description,
            "product_brief": product_name,
            "chat_id": str(chat.get("id", "")),
            "message_text": text,
        }
        command_path = pending_dir / f"{time.time_ns()}-market.json"
        command_path.write_text(json.dumps(command_payload, indent=2) + "\n")
        log_event(
            "telegram-processor",
            "market_command_received",
            f'{product_name} | {product_description}',
        )
        continue

    market_match = market_pattern.match(text)
    if market_match:
        brief = market_match.group(1).strip()
        command_payload = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "command": "market",
            "target": "pipeline",
            "product_brief": brief,
            "chat_id": str(chat.get("id", "")),
            "message_text": text,
        }
        command_path = pending_dir / f"{time.time_ns()}-market.json"
        command_path.write_text(json.dumps(command_payload, indent=2) + "\n")
        log_event("telegram-processor", "market_command_received", brief)
        continue

    if bare_market_pattern.match(text):
        command_payload = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "command": "market_help",
            "target": "market_help",
            "chat_id": str(chat.get("id", "")),
            "message_text": text,
        }
        command_path = pending_dir / f"{time.time_ns()}-market-help.json"
        command_path.write_text(json.dumps(command_payload, indent=2) + "\n")
        log_event("telegram-processor", "market_help_received", text)
        continue

    if help_pattern.match(text):
        command_payload = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "command": "help",
            "target": "help",
            "chat_id": str(chat.get("id", "")),
            "message_text": text,
        }
        command_path = pending_dir / f"{time.time_ns()}-help.json"
        command_path.write_text(json.dumps(command_payload, indent=2) + "\n")
        log_event("telegram-processor", "help_received", text)

if max_update_id is not None:
    next_offset_path.write_text(str(max_update_id + 1))
PY

if [ -s "$NEXT_OFFSET_FILE" ]; then
  mv "$NEXT_OFFSET_FILE" "$OFFSET_FILE"
fi

for command_file in "$PENDING_DIR"/*.json; do
  [ -e "$command_file" ] || break

  command_name="$(python3 - <<'PY' "$command_file"
import json, sys
print(json.loads(open(sys.argv[1], encoding="utf-8").read())["command"])
PY
)"
  target="$(python3 - <<'PY' "$command_file"
import json, sys
print(json.loads(open(sys.argv[1], encoding="utf-8").read()).get("target", ""))
PY
)"
  product_brief="$(python3 - <<'PY' "$command_file"
import json, sys
print(json.loads(open(sys.argv[1], encoding="utf-8").read()).get("product_brief", ""))
PY
)"
  product_name="$(python3 - <<'PY' "$command_file"
import json, sys
print(json.loads(open(sys.argv[1], encoding="utf-8").read()).get("product_name", ""))
PY
)"
  product_description="$(python3 - <<'PY' "$command_file"
import json, sys
print(json.loads(open(sys.argv[1], encoding="utf-8").read()).get("product_description", ""))
PY
)"

  ack_message=""
  case "$command_name" in
    help)
      ack_message=$'Available commands:\n/market "product" (product description)\n/run pipeline\n/run master-coordinator\n/run strategy-research\n/run ideation-planning\n/run content-creation\n/run review-optimization\n/run approval-scheduling\n/run publishing-distribution\n/run engagement-community\n/run analytics-iteration\n/run content-scaling\n/approve <stage-id> <comments>\n/reject <stage-id> <reason>\n/changes <stage-id> <comments>'
      ;;
    market)
      python3 - <<'PY' "$ROOT_DIR/workspace" "$product_brief" "$product_name" "$product_description"
import json, sys
from datetime import datetime, timezone
from pathlib import Path

workspace_dir = Path(sys.argv[1])
intake_dir = workspace_dir / "intake"
projects_dir = workspace_dir / "projects"
product_brief = sys.argv[2]
product_name = sys.argv[3]
product_description = sys.argv[4]
created_at = datetime.now(timezone.utc).isoformat()
payload = {
    "created_at": created_at,
    "source": "telegram",
    "product_brief": product_brief,
}
if product_name:
    payload["product_name"] = product_name
if product_description:
    payload["product_description"] = product_description
project_slug_source = product_name or product_brief or "campaign"
project_slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in project_slug_source).strip("-")
project_slug = "-".join(filter(None, project_slug.split("-"))) or "campaign"
timestamp = "".join(ch.lower() for ch in created_at if ch.isalnum())
project_id = f"{timestamp}-{project_slug[:80]}".strip("-")
project_relative_path = Path("projects") / project_id
project_root = workspace_dir / project_relative_path
project_root.mkdir(parents=True, exist_ok=True)
project_payload = {
    "project_id": project_id,
    "project_slug": project_id,
    "project_relative_path": str(project_relative_path),
    "project_root": str(project_root),
    "created_at": created_at,
    "campaign_brief": payload.get("product_brief", ""),
    "product_name": payload.get("product_name", ""),
    "source": payload["source"],
    "active_campaign": payload,
}
path = intake_dir / "current-brief.json"
intake_dir.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
(intake_dir / "active-project.json").write_text(
    json.dumps(project_payload, indent=2) + "\n",
    encoding="utf-8",
)
project_intake_dir = project_root / "intake"
project_intake_dir.mkdir(parents=True, exist_ok=True)
(project_root / "project.json").write_text(
    json.dumps(project_payload, indent=2) + "\n",
    encoding="utf-8",
)
(project_intake_dir / "current-brief.json").write_text(
    json.dumps(payload, indent=2) + "\n",
    encoding="utf-8",
)
PY
      nohup "$ROOT_DIR/scripts/run-pipeline.sh" >>"$ROOT_DIR/workspace/logs/telegram-run-pipeline.log" 2>&1 &
      log_event "market_started" "pipeline"
      ack_message="Saved the product context and started the marketing pipeline."
      ;;
    market_help)
      log_event "market_help_sent" "usage"
      ack_message='Use /market "product" (product description). Example: /market "Picoclaw" (a local AI CRM for plumbers that follows up with leads automatically).'
      ;;
    run)
      case "$target" in
        pipeline)
          nohup "$ROOT_DIR/scripts/run-pipeline.sh" >>"$ROOT_DIR/workspace/logs/telegram-run-pipeline.log" 2>&1 &
          log_event "run_started" "pipeline"
          ack_message="Started pipeline run on this computer."
          ;;
        master-coordinator|strategy-research|ideation-planning|content-creation|review-optimization|approval-scheduling|publishing-distribution|engagement-community|analytics-iteration|content-scaling)
          nohup "$ROOT_DIR/scripts/run-service.sh" "$target" >>"$ROOT_DIR/workspace/logs/telegram-run-${target}.log" 2>&1 &
          log_event "run_started" "$target"
          ack_message="Started ${target} on this computer."
          ;;
        *)
          ack_message="Unknown run target: ${target}"
          ;;
      esac
      ;;
    *)
      ack_message="Unknown Telegram command."
      ;;
  esac

  send_telegram_message "$ack_message"
  log_event "ack_sent" "$command_name"
  mv "$command_file" "$PROCESSED_DIR/$(basename "$command_file")"
done
