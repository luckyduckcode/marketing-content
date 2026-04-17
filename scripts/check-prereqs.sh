#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib.sh"

missing=()
required_commands=(bash curl docker git python3)

for command_name in "${required_commands[@]}"; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    missing+=("$command_name")
  fi
done

if ! docker compose version >/dev/null 2>&1 && ! command -v docker-compose >/dev/null 2>&1; then
  missing+=("docker compose")
fi

if [ "${#missing[@]}" -gt 0 ]; then
  printf 'missing required tools: %s\n' "${missing[*]}" >&2
  exit 1
fi

if command -v nvidia-smi >/dev/null 2>&1; then
  echo "optional GPU support detected via nvidia-smi"
else
  echo "optional GPU support not detected; local AI bootstrap may skip GPU compose overrides"
fi

echo "prerequisites look good"
