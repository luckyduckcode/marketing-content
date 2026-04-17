#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_FILE="$ROOT_DIR/workspace/logs/debug-smoke.log"
AUTO_APPROVE=0

if [ "${1:-}" = "--auto-approve" ]; then
  AUTO_APPROVE=1
fi

mkdir -p "$ROOT_DIR/workspace/logs"
: > "$LOG_FILE"

cd "$ROOT_DIR"

"$ROOT_DIR/scripts/debug-reset.sh" | tee -a "$LOG_FILE"

python3 - <<'PY'
import json
from datetime import datetime, timezone
from pathlib import Path

path = Path("workspace/intake/current-brief.json")
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(
    json.dumps(
        {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "source": "debug-smoke",
            "product_brief": "Debug smoke test product",
            "product_name": "Debug smoke test product",
            "product_description": "a local marketing pipeline smoke-test service with richer campaign context",
        },
        indent=2,
    )
    + "\n",
    encoding="utf-8",
)
PY

echo "running master-coordinator" | tee -a "$LOG_FILE"
"$ROOT_DIR/scripts/run-service.sh" master-coordinator >>"$LOG_FILE" 2>&1

PROJECT_DIR="$(bash "$ROOT_DIR/scripts/current-project-dir.sh" || true)"
if [ -z "$PROJECT_DIR" ]; then
  echo "active project directory was not created" | tee -a "$LOG_FILE"
  exit 1
fi

echo "running strategy-research" | tee -a "$LOG_FILE"
"$ROOT_DIR/scripts/run-service.sh" strategy-research >>"$LOG_FILE" 2>&1 &
STAGE_PID=$!

APPROVAL_FILE="$PROJECT_DIR/approvals/01-strategy-research-approval.json"
for _ in $(seq 1 60); do
  if [ -f "$APPROVAL_FILE" ]; then
    break
  fi
  sleep 1
done

if [ ! -f "$APPROVAL_FILE" ]; then
  echo "strategy approval file did not appear" | tee -a "$LOG_FILE"
  wait "$STAGE_PID"
  exit 1
fi

if [ "$AUTO_APPROVE" -eq 1 ]; then
  echo "auto-approving strategy-research" | tee -a "$LOG_FILE"
  python3 - <<'PY' "$APPROVAL_FILE"
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
approval = json.loads(path.read_text())
approval["status"] = "approved"
approval["decision"] = "approved"
approval["reviewer"] = "debug-smoke"
approval["comments"] = "Auto-approved during smoke test"
path.write_text(json.dumps(approval, indent=2) + "\n", encoding="utf-8")
PY
fi

wait "$STAGE_PID"

echo "smoke test complete" | tee -a "$LOG_FILE"
"$ROOT_DIR/scripts/debug-status.sh"
