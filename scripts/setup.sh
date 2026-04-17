#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WITH_AI=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --with-ai)
      WITH_AI=1
      shift
      ;;
    *)
      echo "usage: setup.sh [--with-ai]" >&2
      exit 1
      ;;
  esac
done

"$ROOT_DIR/scripts/check-prereqs.sh"
"$ROOT_DIR/scripts/init-local.sh"

if [ "$WITH_AI" -eq 1 ]; then
  "$ROOT_DIR/scripts/setup-local-ai.sh"
else
  echo "lightweight setup complete"
  echo "run ./scripts/setup-local-ai.sh when you want to download local model assets"
fi
