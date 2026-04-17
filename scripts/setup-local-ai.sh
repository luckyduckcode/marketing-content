#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VISUAL_ROOT="$ROOT_DIR/workspace/visual-runtime"
MODELS_ROOT="$VISUAL_ROOT/models"
CUSTOM_NODES_ROOT="$VISUAL_ROOT/custom_nodes"
HF_TOKEN_VALUE=""
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib.sh"

log() {
  printf '[setup-local-ai] %s\n' "$*"
}

repair_visual_workspace_permissions() {
  docker run --rm \
    -v "$VISUAL_ROOT:/visual-runtime" \
    python:3.12-slim \
    sh -c "mkdir -p /visual-runtime/models /visual-runtime/custom_nodes /visual-runtime/input /visual-runtime/output && chown -R $LOCAL_UID:$LOCAL_GID /visual-runtime"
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

  docker compose "${compose_args[@]}" "$@"
}

sync_repo() {
  local repo_url="$1"
  local target_dir="$2"
  if [ -d "$target_dir/.git" ]; then
    git -C "$target_dir" fetch --depth 1 origin
    git -C "$target_dir" reset --hard origin/HEAD
  else
    rm -rf "$target_dir"
    git clone --depth 1 "$repo_url" "$target_dir"
  fi
}

download_file() {
  local url="$1"
  local target="$2"
  local tmp_target="${target}.part"
  mkdir -p "$(dirname "$target")"
  if [ -s "$target" ]; then
    log "already present: $(basename "$target")"
    return 0
  fi

  local curl_args=(
    -L
    --fail
    --retry 5
    --retry-delay 5
    --continue-at -
    -o "$tmp_target"
    "$url"
  )
  if [ -n "$HF_TOKEN_VALUE" ]; then
    curl_args=( -H "Authorization: Bearer $HF_TOKEN_VALUE" "${curl_args[@]}" )
  fi

  log "downloading: $url"
  curl "${curl_args[@]}"
  mv "$tmp_target" "$target"
}

verify_telegram() {
  if [ -z "${TELEGRAM_BOT_TOKEN:-}" ] || [ -z "${TELEGRAM_CHAT_ID:-}" ]; then
    log "telegram bot token/chat id not fully configured; skipping API verification"
    return 0
  fi

  python3 - <<'PY'
import json
import os
import urllib.parse
import urllib.request

token = os.environ["TELEGRAM_BOT_TOKEN"]
chat_id = os.environ["TELEGRAM_CHAT_ID"]
base = f"https://api.telegram.org/bot{token}"

for method, params in [
    ("getMe", {}),
    ("getChat", {"chat_id": chat_id}),
]:
    query = urllib.parse.urlencode(params)
    url = f"{base}/{method}" + (f"?{query}" if query else "")
    with urllib.request.urlopen(url, timeout=30) as response:
        payload = json.load(response)
    if not payload.get("ok"):
        raise SystemExit(f"telegram {method} failed")

print("telegram verification passed")
PY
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
  exit 1
}

install_visual_runtime_deps() {
  compose_cmd up -d local-visual-runtime >/dev/null
  wait_for_visual_runtime
  compose_cmd exec -T local-visual-runtime python -m pip install --no-cache-dir -r /workspace/custom_nodes/ComfyUI-GGUF/requirements.txt
  if [ -f "$CUSTOM_NODES_ROOT/ComfyUI-LTXVideo/requirements.txt" ]; then
    compose_cmd exec -T local-visual-runtime python -m pip install --no-cache-dir -r /workspace/custom_nodes/ComfyUI-LTXVideo/requirements.txt
  fi
  compose_cmd restart local-visual-runtime >/dev/null
  wait_for_visual_runtime
}

pull_ollama_model() {
  local model_name="$1"
  if compose_cmd exec -T local-model-runtime ollama list | awk 'NR>1 {print $1}' | grep -Fx "$model_name" >/dev/null; then
    log "ollama model ready: $model_name"
    return 0
  fi
  log "pulling ollama model: $model_name"
  compose_cmd exec -T local-model-runtime ollama pull "$model_name"
}

download_native_ltx_prompt_assets() {
  if [ -z "$HF_TOKEN_VALUE" ]; then
    log "no HF token set; skipping gated native LTX prompt-encoder assets"
    return 0
  fi

  local base_url="https://huggingface.co/google/gemma-3-12b-it-qat-q4_0-unquantized/resolve/main"
  local target_dir="$MODELS_ROOT/text_encoders/gemma-3-12b-it-qat-q4_0-unquantized"
  mkdir -p "$target_dir"
  for filename in config.json generation_config.json model-00001-of-00005.safetensors model-00002-of-00005.safetensors model-00003-of-00005.safetensors model-00004-of-00005.safetensors model-00005-of-00005.safetensors model.safetensors.index.json tokenizer.json tokenizer_config.json; do
    download_file "$base_url/$filename" "$target_dir/$filename"
  done
}

main() {
  cd "$ROOT_DIR"

  load_project_env "$ROOT_DIR"
  ensure_workspace_layout "$ROOT_DIR"
  HF_TOKEN_VALUE="${HF_TOKEN:-${HUGGINGFACE_TOKEN:-}}"

  export LOCAL_UID="$(id -u)"
  export LOCAL_GID="$(id -g)"

  repair_visual_workspace_permissions

  mkdir -p \
    "$MODELS_ROOT/diffusion_models" \
    "$MODELS_ROOT/unet" \
    "$MODELS_ROOT/text_encoders" \
    "$MODELS_ROOT/vae" \
    "$MODELS_ROOT/checkpoints" \
    "$MODELS_ROOT/latent_upscale_models" \
    "$MODELS_ROOT/loras" \
    "$CUSTOM_NODES_ROOT"

  sync_repo "https://github.com/city96/ComfyUI-GGUF.git" "$CUSTOM_NODES_ROOT/ComfyUI-GGUF"
  sync_repo "https://github.com/Lightricks/ComfyUI-LTXVideo.git" "$CUSTOM_NODES_ROOT/ComfyUI-LTXVideo"

  download_file \
    "https://huggingface.co/unsloth/FLUX.2-klein-9B-GGUF/resolve/main/flux-2-klein-9b-Q5_0.gguf" \
    "$MODELS_ROOT/unet/flux-2-klein-9b-Q5_0.gguf"
  ln -sfn ../unet/flux-2-klein-9b-Q5_0.gguf "$MODELS_ROOT/diffusion_models/flux-2-klein-9b-Q5_0.gguf"
  download_file \
    "https://huggingface.co/Comfy-Org/flux2-klein-9B/resolve/main/split_files/text_encoders/qwen_3_8b_fp8mixed.safetensors" \
    "$MODELS_ROOT/text_encoders/qwen_3_8b_fp8mixed.safetensors"
  download_file \
    "https://huggingface.co/Comfy-Org/flux2-klein-9B/resolve/main/split_files/vae/flux2-vae.safetensors" \
    "$MODELS_ROOT/vae/flux2-vae.safetensors"

  download_file \
    "https://huggingface.co/Lightricks/LTX-Video/resolve/main/ltxv-2b-0.9.8-distilled.safetensors" \
    "$MODELS_ROOT/checkpoints/ltxv-2b-0.9.8-distilled.safetensors"
  download_file \
    "https://huggingface.co/Lightricks/LTX-Video/resolve/main/ltxv-spatial-upscaler-0.9.8.safetensors" \
    "$MODELS_ROOT/latent_upscale_models/ltxv-spatial-upscaler-0.9.8.safetensors"

  download_native_ltx_prompt_assets

  compose_cmd up -d local-model-runtime >/dev/null
  wait_for_model_runtime
  pull_ollama_model "${PICOCLAW_MASTER_MODEL_NAME:-qwen2.5:7b}"
  pull_ollama_model "${PICOCLAW_MANAGER_MODEL_NAME:-qwen2.5:7b}"
  pull_ollama_model "${PICOCLAW_WORKER_MODEL_NAME:-llama3.2:3b}"
  if [ "${PICOCLAW_COPYWRITING_ENABLED:-true}" = "true" ]; then
    pull_ollama_model "${PICOCLAW_COPYWRITER_MODEL_NAME:-qwen2.5:7b}"
  fi

  install_visual_runtime_deps
  verify_telegram
  compose_cmd stop local-model-runtime local-visual-runtime >/dev/null || true

  log "setup complete"
  log "local AI runtimes were stopped after setup; they now start only when a Telegram command triggers work"
  log "Flux image and native LTX video model assets are installed"
  log "native LTX video workflow uses /configs/workflows/ltx-distilled-video-workflow.json by default"
  log "gated Gemma prompt-encoder assets remain optional"
}

main "$@"
