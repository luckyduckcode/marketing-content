#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="${1:-${ROOT_DIR%/}.local-backup-$STAMP}"

# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib.sh"

mkdir -p "$BACKUP_DIR"

move_if_present() {
  local source_path="${1:?source path required}"
  local target_path="${2:?target path required}"
  [ -e "$source_path" ] || return 0
  mkdir -p "$(dirname "$target_path")"
  mv "$source_path" "$target_path"
  printf 'moved %s -> %s\n' "$source_path" "$target_path"
}

if [ -f "$ROOT_DIR/.env" ] && [ ! -f "$ROOT_DIR/.env.local" ]; then
  mv "$ROOT_DIR/.env" "$ROOT_DIR/.env.local"
  echo "moved .env -> .env.local"
elif [ -f "$ROOT_DIR/.env" ]; then
  move_if_present "$ROOT_DIR/.env" "$BACKUP_DIR/.env"
fi

move_if_present "$ROOT_DIR/workspace" "$BACKUP_DIR/workspace"

if [ -f "$ROOT_DIR/json" ] && file "$ROOT_DIR/json" | grep -qi 'PostScript'; then
  move_if_present "$ROOT_DIR/json" "$BACKUP_DIR/json"
fi

find "$ROOT_DIR" -type d \( -name '__pycache__' -o -name '.pytest_cache' \) -prune -exec rm -rf {} +

ensure_workspace_layout "$ROOT_DIR"

echo "repository is now trimmed for GitHub"
echo "local backup saved at: $BACKUP_DIR"
