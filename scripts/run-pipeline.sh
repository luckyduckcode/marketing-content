#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT_DIR/workspace/logs"
mkdir -p "$LOG_DIR"

log_event() {
  "$ROOT_DIR/scripts/log-event.sh" "run-pipeline" "$1" "$2" >/dev/null 2>&1 || true
}

services=(
  master-coordinator
  strategy-research
  ideation-planning
  content-creation
  review-optimization
  approval-scheduling
  publishing-distribution
  engagement-community
  analytics-iteration
  content-scaling
)

log_event "pipeline_started" "full pipeline"
for service in "${services[@]}"; do
  log_event "pipeline_service" "$service"
  "$ROOT_DIR/scripts/run-service.sh" "$service" >>"$LOG_DIR/${service}.log" 2>&1
done
log_event "pipeline_completed" "full pipeline"
