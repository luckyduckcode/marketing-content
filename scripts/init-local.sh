#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib.sh"

ensure_workspace_layout "$ROOT_DIR"

if [ ! -f "$ROOT_DIR/.env.local" ]; then
  cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env.local"
  echo "created .env.local from .env.example"
else
  echo ".env.local already exists"
fi

echo "workspace directories are ready"
echo "edit .env.local with your local settings before using Telegram delivery"
