#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACTIVE_PROJECT_FILE="$ROOT_DIR/workspace/intake/active-project.json"

if [ ! -f "$ACTIVE_PROJECT_FILE" ]; then
  exit 0
fi

python3 - <<'PY' "$ACTIVE_PROJECT_FILE"
import json
from pathlib import Path
import sys

payload = json.loads(open(sys.argv[1], encoding="utf-8").read())
root = Path(sys.argv[1]).resolve().parents[1]
relative_path = str(payload.get("project_relative_path", "")).strip()
if relative_path:
    print(str(root / relative_path))
else:
    project_root = str(payload.get("project_root", "")).strip()
    if project_root:
        print(project_root)
PY
