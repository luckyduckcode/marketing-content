#!/usr/bin/env bash

project_root() {
  cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd
}

load_project_env() {
  local root_dir="${1:?root dir required}"
  local env_file=""
  for env_file in "$root_dir/.env" "$root_dir/.env.local"; do
    [ -f "$env_file" ] || continue
    set -a
    # shellcheck disable=SC1090
    . "$env_file"
    set +a
  done
}

ensure_workspace_layout() {
  local root_dir="${1:?root dir required}"
  mkdir -p \
    "$root_dir/workspace/approvals" \
    "$root_dir/workspace/handoffs" \
    "$root_dir/workspace/intake" \
    "$root_dir/workspace/locks" \
    "$root_dir/workspace/logs" \
    "$root_dir/workspace/ollama/models" \
    "$root_dir/workspace/outbound/approvals" \
    "$root_dir/workspace/outbound/campaign-bundles" \
    "$root_dir/workspace/outbound/experiments" \
    "$root_dir/workspace/outbound/sent" \
    "$root_dir/workspace/outbound/social" \
    "$root_dir/workspace/projects" \
    "$root_dir/workspace/queues" \
    "$root_dir/workspace/reports" \
    "$root_dir/workspace/telegram/commands/pending" \
    "$root_dir/workspace/telegram/commands/processed" \
    "$root_dir/workspace/visual-runtime/custom_nodes" \
    "$root_dir/workspace/visual-runtime/input" \
    "$root_dir/workspace/visual-runtime/models" \
    "$root_dir/workspace/visual-runtime/output"
}
