#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$ROOT_DIR"

ACTIVE_PROJECT_DIR="$(bash "$ROOT_DIR/scripts/current-project-dir.sh" || true)"
STATUS_ROOT="${ACTIVE_PROJECT_DIR:-$ROOT_DIR/workspace}"

echo "=== compose ==="
docker compose version
echo

echo "=== containers ==="
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}'
echo

echo "=== intake ==="
if [ -f workspace/intake/active-project.json ]; then
  cat workspace/intake/active-project.json
elif [ -f workspace/intake/current-brief.json ]; then
  cat workspace/intake/current-brief.json
else
  echo "no active intake"
fi
echo

echo "=== project root ==="
echo "${ACTIVE_PROJECT_DIR:-no active project directory}"
echo

echo "=== reports ==="
ls -lt "$STATUS_ROOT/reports" 2>/dev/null | head -n 20 || true
echo

echo "=== approvals ==="
ls -lt "$STATUS_ROOT/approvals" 2>/dev/null | head -n 20 || true
echo

echo "=== handoffs ==="
ls -lt "$STATUS_ROOT/handoffs" 2>/dev/null | head -n 20 || true
echo

echo "=== outbound ==="
find "$STATUS_ROOT/outbound" -maxdepth 3 -type f 2>/dev/null | sort || true
echo

echo "=== telegram commands ==="
find workspace/telegram/commands -maxdepth 2 -type f 2>/dev/null | sort || true
echo

echo "=== recent logs ==="
for f in workspace/logs/*.log; do
  [ -e "$f" ] || continue
  echo "FILE: $f"
  tail -n 20 "$f"
  echo
done
