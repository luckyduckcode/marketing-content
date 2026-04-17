#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$ROOT_DIR"

find workspace/reports -type f ! -name '.gitkeep' -delete 2>/dev/null || true
find workspace/handoffs -type f ! -name '.gitkeep' -delete 2>/dev/null || true
find workspace/approvals -type f ! -name '.gitkeep' -delete 2>/dev/null || true
find workspace/outbound -type f ! -name '.gitkeep' -delete 2>/dev/null || true
find workspace/queues -type f ! -name '.gitkeep' -delete 2>/dev/null || true
find workspace/telegram -type f ! -name '.gitkeep' -delete 2>/dev/null || true
find workspace/logs -type f ! -name '.gitkeep' -delete 2>/dev/null || true
find workspace/locks -type f -delete 2>/dev/null || true
rm -f workspace/intake/current-brief.json
rm -f workspace/intake/active-project.json
find workspace/projects -mindepth 1 -maxdepth 1 -exec rm -rf {} + 2>/dev/null || true

echo "workspace reset"
