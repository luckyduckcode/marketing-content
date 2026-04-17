#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="${1:?usage: run-service.sh <compose-service>}"
LOCK_DIR="$ROOT_DIR/workspace/locks"
LOCK_FILE="$LOCK_DIR/${SERVICE_NAME}.lock"
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib.sh"

mkdir -p "$LOCK_DIR" "$ROOT_DIR/workspace/logs"

log_event() {
  "$ROOT_DIR/scripts/log-event.sh" "run-service" "$1" "$2" >/dev/null 2>&1 || true
}

telegram_delivery_configured() {
  [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_CHAT_ID:-}" ]
}

deliver_stage_outputs() {
  if ! telegram_delivery_configured; then
    return 0
  fi

  case "$SERVICE_NAME" in
    publishing-distribution)
      log_event "delivery_started" "telegram-social"
      "$ROOT_DIR/scripts/send-telegram-social.sh"
      log_event "delivery_completed" "telegram-social"
      ;;
    content-scaling)
      log_event "delivery_started" "telegram-bundle"
      "$ROOT_DIR/scripts/send-telegram-bundle.sh"
      log_event "delivery_completed" "telegram-bundle"
      ;;
  esac
}

docker_gpu_supported() {
  local mode="${PICOCLAW_ENABLE_DOCKER_GPU:-auto}"
  if [ "$mode" = "false" ]; then
    return 1
  fi
  if [ "$mode" = "true" ]; then
    return 0
  fi

  if ! command -v nvidia-smi >/dev/null 2>&1; then
    return 1
  fi

  docker info 2>/dev/null | grep -qi 'nvidia'
}

compose_file_args() {
  printf '%s\n' -f "$ROOT_DIR/docker-compose.yml"
  if [ -f "$ROOT_DIR/docker-compose.gpu.yml" ] && docker_gpu_supported; then
    printf '%s\n' -f "$ROOT_DIR/docker-compose.gpu.yml"
  fi
}

compose_cmd() {
  local compose_args=()
  mapfile -t compose_args < <(compose_file_args)

  if command -v docker-compose >/dev/null 2>&1; then
    docker-compose "${compose_args[@]}" "$@"
    return
  fi

  if docker compose version >/dev/null 2>&1; then
    docker compose "${compose_args[@]}" "$@"
    return
  fi

  echo "docker compose or docker-compose is required" >&2
  exit 1
}

compose_cmd_with_timeout() {
  local timeout_seconds="$1"
  shift
  local compose_args=()
  mapfile -t compose_args < <(compose_file_args)

  if command -v docker-compose >/dev/null 2>&1; then
    timeout "$timeout_seconds" docker-compose "${compose_args[@]}" "$@"
    return
  fi

  if docker compose version >/dev/null 2>&1; then
    timeout "$timeout_seconds" docker compose "${compose_args[@]}" "$@"
    return
  fi

  echo "docker compose or docker-compose is required" >&2
  exit 1
}

repair_workspace_permissions() {
  docker run --rm \
    -v "$ROOT_DIR/workspace:/workspace" \
    python:3.12-slim \
    sh -c "chown -R $LOCAL_UID:$LOCAL_GID /workspace/queues /workspace/locks 2>/dev/null || true"
}

wait_for_model_runtime() {
  for _ in $(seq 1 60); do
    if compose_cmd exec -T local-model-runtime ollama list >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done

  echo "local-model-runtime did not become ready" >&2
  exit 1
}

wait_for_visual_runtime() {
  local health_url="${PICOCLAW_VISUAL_RUNTIME_HEALTHCHECK_URL:-http://127.0.0.1:8188/history}"
  for _ in $(seq 1 90); do
    if curl -fsS "$health_url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done

  echo "local-visual-runtime did not become ready" >&2
  return 1
}

ensure_copywriter_model() {
  local model_name="$1"
  if [ -z "$model_name" ]; then
    return 0
  fi

  log_event "model_runtime_starting" "local-model-runtime"
  compose_cmd_with_timeout "${PICOCLAW_SERVICE_START_TIMEOUT_SECONDS:-300}" up -d local-model-runtime >/dev/null
  wait_for_model_runtime

  if compose_cmd exec -T local-model-runtime ollama list | awk 'NR>1 {print $1}' | grep -Fx "$model_name" >/dev/null; then
    log_event "model_ready" "$model_name"
    return 0
  fi

  log_event "model_pull_started" "$model_name"
  compose_cmd exec -T local-model-runtime ollama pull "$model_name"
  log_event "model_pull_completed" "$model_name"
}

ensure_required_models() {
  local models=()
  models+=("${PICOCLAW_MASTER_MODEL_NAME:-${PICOCLAW_MANAGER_MODEL_NAME:-qwen2.5:7b}}")
  models+=("${PICOCLAW_MANAGER_MODEL_NAME:-qwen2.5:7b}")
  models+=("${PICOCLAW_WORKER_MODEL_NAME:-llama3.2:3b}")
  if [ "${PICOCLAW_COPYWRITING_ENABLED:-true}" = "true" ]; then
    models+=("${PICOCLAW_COPYWRITER_MODEL_NAME:-${PICOCLAW_MANAGER_MODEL_NAME:-qwen2.5:7b}}")
  fi

  local seen=""
  local model_name=""
  for model_name in "${models[@]}"; do
    if [ -z "$model_name" ]; then
      continue
    fi
    case "|$seen|" in
      *"|$model_name|"*) continue ;;
    esac
    seen="${seen}|${model_name}"
    ensure_copywriter_model "$model_name"
  done
}

ensure_visual_runtime() {
  if [ "${PICOCLAW_VISUAL_GENERATION_ENABLED:-true}" != "true" ]; then
    return 0
  fi

  local start_timeout="${PICOCLAW_VISUAL_RUNTIME_START_TIMEOUT_SECONDS:-${PICOCLAW_SERVICE_START_TIMEOUT_SECONDS:-300}}"
  log_event "visual_runtime_starting" "local-visual-runtime"
  if compose_cmd_with_timeout "$start_timeout" up -d local-visual-runtime >/dev/null; then
    :
  else
    status=$?
    if [ "$status" -eq 124 ]; then
      log_event "visual_runtime_start_timeout" "local-visual-runtime timeout=${start_timeout}s"
      echo "local-visual-runtime did not start within ${start_timeout}s; continuing without visual generation runtime" >&2
      return 0
    fi

    log_event "visual_runtime_start_failed" "local-visual-runtime exit=${status}"
    echo "local-visual-runtime failed to start (exit ${status}); continuing without visual generation runtime" >&2
    return 0
  fi
  if wait_for_visual_runtime; then
    log_event "visual_runtime_ready" "local-visual-runtime"
  else
    log_event "visual_runtime_unavailable" "local-visual-runtime healthcheck_failed"
  fi
}

cd "$ROOT_DIR"
log_event "service_requested" "$SERVICE_NAME"

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  log_event "service_locked" "$SERVICE_NAME"
  echo "service already running: $SERVICE_NAME"
  exit 0
fi

load_project_env "$ROOT_DIR"
ensure_workspace_layout "$ROOT_DIR"

export LOCAL_UID="$(id -u)"
export LOCAL_GID="$(id -g)"

repair_workspace_permissions

case "$SERVICE_NAME" in
  strategy-research|ideation-planning|content-creation|review-optimization|approval-scheduling|publishing-distribution|engagement-community|analytics-iteration|content-scaling)
    ensure_required_models
    ;;
esac

case "$SERVICE_NAME" in
  content-scaling)
    ensure_visual_runtime
    ;;
esac

log_event "service_started" "$SERVICE_NAME"
if compose_cmd run --build --no-deps --rm "$SERVICE_NAME"; then
  deliver_stage_outputs
  log_event "service_completed" "$SERVICE_NAME"
else
  status=$?
  log_event "service_failed" "${SERVICE_NAME} exit=${status}"
  exit "$status"
fi
