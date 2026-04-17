# Nested AI Agent Digital Marketing Docker Assembly Line

This stack turns the two source notes into a concrete three-tier marketing factory:

1. **Master coordinator container** runs the cross-channel orchestration and reporting layer.
2. **Stage node containers** map to the nine organic marketing workflow stages.
3. **Nested manager + worker agents** inside each node define approvals, task routing, and automation ownership.

## Architecture

| Layer | Container role | Responsibility |
| --- | --- | --- |
| Master | `master-coordinator` | Orchestrates the full pipeline, tracks handoffs, and writes roll-up reports |
| Manager | One manager profile per stage config | Approves work, allocates worker effort, enforces quality/resource gates |
| Worker | Multiple worker profiles per stage config | Executes research, creation, optimization, publishing, and reporting tasks |

## Stage mapping

| Stage | Service | Main outputs |
| --- | --- | --- |
| Strategy & Research | `strategy-research` | Personas, keyword gap map, content pillars |
| Ideation & Planning | `ideation-planning` | Editorial calendar, prioritized briefs |
| Content Creation | `content-creation` | Drafts, creative assets, scripts |
| Review & Optimization | `review-optimization` | SEO-ready, brand-safe polished assets |
| Approval & Scheduling | `approval-scheduling` | Approved queue, captions, send schedule |
| Publishing & Distribution | `publishing-distribution` | Live posts and repurposed channel assets |
| Engagement & Community | `engagement-community` | Replies, moderation actions, UGC prompts |
| Analytics & Iteration | `analytics-iteration` | KPI report, winners/losers, next-cycle actions |
| Content Scaling | `content-scaling` | 90-day daily platform plan, scaling matrix, reuse rules, 630 bundled content files, and batched visual-generation manifests |

## Files

- `docker-compose.yml`: full assembly line topology
- `agent-runtime/`: shared container image and runtime
- `configs/pipeline.json`: coordinator view of the whole line
- `configs/stages/*.json`: nested manager/worker definitions per stage
- `scripts/`: host-side setup, cleanup, cron, and Telegram delivery scripts
- `workspace/`: local-only runtime state created by setup scripts and ignored by Git

## GitHub-safe repo layout

This repository is intended to stay lightweight on GitHub:

1. local secrets live in `.env.local`
2. generated campaign outputs, queues, logs, local model files, and Telegram receipts stay under `workspace/`
3. `workspace/` and `.env.local` are intentionally ignored by Git and recreated locally

If you need to strip a working directory back down before publishing, run:

```bash
./scripts/prepare-github.sh
```

## Run

```bash
./scripts/setup.sh
${EDITOR:-nano} .env.local
./scripts/setup-local-ai.sh   # optional: downloads local model assets
./scripts/install-cron.sh
```

This install path leaves the stack **idle by default**. No marketing stage, coordinator, Ollama runtime, or ComfyUI runtime stays up until a Telegram command such as `/market "product" (description)` or `/run <service>` is received and processed.

Each new marketing project gets its own workspace under `workspace/projects/<project-id>/`. Stage runs write structured output into that project directory's `reports`, `approvals`, `handoffs`, and `outbound` folders, while `workspace/intake/active-project.json` points to the current active project.

## Local automation and Telegram delivery

Social publishing is set up for **manual posting via Telegram**, not direct social-network APIs:

1. The `publishing-distribution` stage writes a Telegram-ready package into the active project's `workspace/projects/<project-id>/outbound/social/`.
2. `scripts/send-telegram-social.sh` sends the latest package to your Telegram bot chat.
3. `scripts/send-telegram-bundle.sh` sends the latest campaign bundle to your Telegram bot chat. When the deliverable is too large for a single Telegram upload, it automatically falls back to Telegram-sized multipart visual-delivery zips.
4. You review the package in Telegram and post it manually to social platforms.

Host-side automation is handled with cron-friendly scripts:

- `scripts/run-service.sh <service>`: run one Compose service with a lockfile
- `scripts/run-pipeline.sh`: run the whole pipeline in order
- `scripts/debug-reset.sh`: clear generated workspace state so you can test from a clean slate
- `scripts/debug-status.sh`: print intake, reports, approvals, handoffs, logs, and running containers
- `scripts/debug-smoke.sh --auto-approve`: run a local smoke flow through the first approval gate
- `scripts/send-telegram-approvals.sh`: send pending approval requests to Telegram
- `scripts/process-telegram-approvals.sh`: process Telegram run and approval commands into local actions
- `scripts/send-telegram-social.sh`: send the latest Telegram social package
- `scripts/send-telegram-bundle.sh`: send the latest campaign bundle or multipart visual-delivery zips when the archive is oversized
- `scripts/install-cron.sh`: install the Telegram poller/delivery crontab on this computer
- `workspace/intake/current-brief.json`: the active product/campaign brief used by the pipeline
- `workspace/intake/active-project.json`: the active project pointer and metadata for the current run
- `workspace/logs/process-events.log`: timestamped cross-process event log for debugging

Telegram settings live in `.env.local`:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `TELEGRAM_MESSAGE_THREAD_ID` (optional, for forum/topic chats)

Install the sample crontab with:

```bash
./scripts/install-cron.sh
```

It uses an **event-driven** schedule: Telegram commands trigger the pipeline or a specific stage on demand, stage completion now attempts Telegram delivery immediately, and cron remains a fallback poller that sends any newly generated approval, social, or bundle outputs. It does **not** keep re-running every stage on a timer.

## GPU acceleration

`docker-compose.yml` now requests the NVIDIA GPU directly for `local-model-runtime` (Ollama) and `local-visual-runtime` (ComfyUI). This stack is GPU-only for local AI runtimes: if Docker cannot satisfy `gpus: all`, startup should fail instead of silently falling back to CPU.

If the host has an NVIDIA GPU but Docker still rejects `--gpus all`, the missing piece is host setup (usually NVIDIA Container Toolkit / Docker NVIDIA runtime), not the marketing pipeline code.

All Compose services are also marked with the `on-demand` profile so `docker compose up` does not eagerly start the pipeline. Stage services and local AI runtimes are started explicitly by the helper scripts or by Telegram-triggered commands.

You can also start work directly from Telegram:

```text
/market "Picoclaw" (a local AI CRM for plumbers that helps them follow up with leads automatically)
/run pipeline
/run strategy-research
/run publishing-distribution
/run content-scaling
/help
```

`/run` is whitelisted to the pipeline and the defined stage service names only.

`/market "product" (product description)` does two things in one message:

1. saves your product name plus description into `workspace/intake/current-brief.json`
2. creates a fresh project directory under `workspace/projects/<project-id>/` and updates `workspace/intake/active-project.json`
3. starts the full marketing pipeline on this computer

That intake brief is then attached to the master report, stage manager reports, and downstream handoffs.

The product description is not just stored for reference: the copywriter prompt uses it as source material so each asset can be grounded in the actual offer, catalog, audience, and use cases instead of generic marketing filler.

When stage 09 runs, it now also creates **batched visual-generation jobs** for local image/video creation. The stack keeps `local-visual-runtime` as the default ComfyUI service, but the runtime now supports **separate Flux image and LTX video workflows**. The default image workflow is `configs/workflows/flux-klein-image-workflow.json`, the default native video workflow is `configs/workflows/ltx-distilled-video-workflow.json`, native ComfyUI video outputs are downloaded directly when the workflow returns them, and the older still-image-to-MP4 path remains as a fallback when native LTX video output is unavailable. Batch manifests are written into the active project's `outbound/visual-batches/`, generated media is written under that project's `outbound/visual-content/generated/<campaign-slug>/`, and the runtime automatically assembles a dedicated `outbound/media-packages/<campaign-slug>-media/` directory plus a single `...-media.zip`. The main campaign bundle zip also includes the rendered files under a top-level `media/` directory.

If the visual runtime is slow or unavailable, `./scripts/run-service.sh content-scaling` no longer hangs indefinitely. Startup is bounded by `PICOCLAW_SERVICE_START_TIMEOUT_SECONDS` and `PICOCLAW_VISUAL_RUNTIME_START_TIMEOUT_SECONDS`; if ComfyUI still is not ready in time, stage 09 continues and writes the non-visual scaling outputs while recording that visual generation was unavailable for that run.

## Test and debug workflow

Use these commands locally when you want to troubleshoot the system:

```bash
./scripts/debug-reset.sh
./scripts/debug-smoke.sh --auto-approve
./scripts/debug-status.sh
```

What they do:

1. `debug-reset.sh` clears generated reports, approvals, handoffs, outbound files, queue state, Telegram command state, and logs.
2. `debug-smoke.sh --auto-approve` seeds a test intake, runs `master-coordinator`, runs `strategy-research`, waits for the first approval file, auto-approves it, and exits.
3. `debug-status.sh` prints the current intake, Docker container status, recent artifacts, queued Telegram commands, and recent logs.

That gives you a repeatable local loop for testing and debugging without waiting on live Telegram traffic.

The main timestamped trace is:

```bash
tail -f workspace/logs/process-events.log
```

## Automated approvals

Approval checkpoints still exist in the workflow metadata at these stages:

1. `01-strategy-research`
2. `02-ideation-planning`
3. `04-review-optimization`
4. `05-approval-scheduling`
5. `08-analytics-iteration`

For those stages, the node writes its manager report first, then immediately writes an auto-approved record to `<active-project>/approvals/<stage-id>-approval.json` and releases the downstream handoff without waiting on Telegram or manual edits. That keeps the pipeline moving while preserving an approval audit trail in the project workspace.

Example approval record:

```json
{
  "stage_id": "04-review-optimization",
  "status": "approved",
  "decision": "approved",
  "reviewer": "automation",
  "comments": "Automatically approved by runtime."
}
```

## Single-machine queued execution

PicoClaw itself can stay lightweight. The queueing in this stack is for the shared **local model backends**:

1. All stage node containers can start after `master-coordinator`.
2. Each node waits for its upstream handoff file before doing stage work.
3. Qwen coordinator and manager work share one queue.
4. Llama worker work shares a separate queue.
5. The copywriter path can use its own queue while stage 3 drafts and stage 6 final publishing copy are being generated.

That keeps the assembly line moving without flooding the single-machine inference backend.

## Local model wiring

The runtime is prepared for PicoClaw-style local model orchestration through environment variables:

```bash
cp .env.example .env.local
```

- `PICOCLAW_MODEL_ENDPOINT`: local model HTTP endpoint, default `http://local-model-runtime:11434`
- `PICOCLAW_MASTER_MODEL_NAME`: coordinator model, default `qwen2.5:7b`
- `PICOCLAW_MANAGER_MODEL_NAME`: manager model, default `qwen2.5:7b`
- `PICOCLAW_WORKER_MODEL_NAME`: worker model, default `llama3.2:3b`
- `PICOCLAW_COPYWRITER_MODEL_NAME`: model used to write and polish marketing copy, default `qwen2.5:7b`
- `PICOCLAW_COPYWRITING_ENABLED`: turn local model copy generation on or off
- `PICOCLAW_MASTER_QUEUE_NAME`: shared queue for coordinator access to the Qwen backend
- `PICOCLAW_MANAGER_QUEUE_NAME`: shared queue for manager access to the Qwen backend
- `PICOCLAW_WORKER_QUEUE_NAME`: shared queue for worker access to the Llama backend
- `PICOCLAW_COPYWRITER_QUEUE_NAME`: queue used for stage 3 and stage 6 copywriting calls
- `PICOCLAW_*_QUEUE_MAX_CONCURRENCY`: per-queue concurrency cap, default `1`
- `PICOCLAW_QUEUE_DIR`: shared queue spool directory
- `PICOCLAW_STAGE_WAIT_TIMEOUT_SECONDS`: how long a node waits for its upstream handoff
- `PICOCLAW_COPYWRITER_TIMEOUT_SECONDS`: timeout for each copywriting model request
- `PICOCLAW_COPYWRITER_TEMPERATURE`: sampling temperature used for copy generation
- `PICOCLAW_MODEL_NAME`: fallback model if you want a single override across the stack
- `ORGANIZATION_NAME`: top-level marketing org label
- `PICOCLAW_VISUAL_IMAGE_WORKFLOW_PATH`: exported ComfyUI workflow JSON for Flux image jobs, default `configs/workflows/flux-klein-image-workflow.json`
- `PICOCLAW_VISUAL_IMAGE_MODEL_NAME`: image-model selector for template workflows, default `flux-2-klein-9b-Q5_0.gguf`
- `PICOCLAW_VISUAL_IMAGE_MODEL_ENDPOINT`: optional separate image runtime endpoint if you split Flux onto its own ComfyUI instance
- `PICOCLAW_VISUAL_VIDEO_WORKFLOW_PATH`: exported ComfyUI workflow JSON for native LTX video jobs, default `configs/workflows/ltx-distilled-video-workflow.json`
- `PICOCLAW_VISUAL_VIDEO_MODEL_NAME`: video-model selector for native LTX workflows, default `ltxv-2b-0.9.8-distilled.safetensors`
- `PICOCLAW_VISUAL_VIDEO_MODEL_ENDPOINT`: optional separate video runtime endpoint if you split LTX-V onto its own ComfyUI instance
- `PICOCLAW_VISUAL_VIDEO_FRAME_RATE`: native LTX video frame rate, default `25`

Default routing now matches the minimal viable split setup:

| Role | Default model | Why |
| --- | --- | --- |
| Master coordinator | `qwen2.5:7b` | Smallest coordinator/manager default that still has decent planning and structured-output behavior |
| Stage managers | `qwen2.5:7b` | Light enough for local use while remaining usable for approvals and handoffs |
| Workers | `llama3.2:3b` | Minimal practical worker model for drafting, summaries, and repetitive execution tasks |
| Copywriter | `qwen2.5:7b` | Better quality local drafting and polishing for marketing assets without moving off the box |

Stage `03-content-creation` now asks the local copywriter model for first-pass drafts, stage `06-publishing-distribution` asks it again for publish-ready platform copy, and stage `09-content-scaling` runs the copywriter once per scaled asset so the 90-day content set is individually generated instead of emitted as one repeated template. The runtime uses an Ollama-compatible `/api/generate` endpoint and records whether each asset came from the local model or from the template fallback if the endpoint is unavailable.

`docker-compose.yml` now includes a `local-model-runtime` Ollama service, and `scripts/run-service.sh` ensures that runtime is up and that the copywriter model is pulled before copy-heavy stages run.

For visual generation, the runtime still checks which ComfyUI checkpoints are actually installed before submitting legacy checkpoint-based image jobs. If `PICOCLAW_VISUAL_CHECKPOINT_NAME` is missing in the container image, stage `09-content-scaling` automatically falls back to an available checkpoint instead of failing every media render with HTTP 400. The shipped defaults now point images at `flux-klein-image-workflow.json` and native video at `ltx-distilled-video-workflow.json`. If you want to swap either side out, set `PICOCLAW_VISUAL_IMAGE_WORKFLOW_PATH` or `PICOCLAW_VISUAL_VIDEO_WORKFLOW_PATH` and place the matching model files in the mounted `workspace/visual-runtime/models/` tree. The runtime will send image jobs through the Flux workflow, video jobs through the LTX workflow, record the workflow/model names in result metadata, and save native video outputs directly when the workflow returns them.

To bootstrap the local AI stack on one machine, run:

```bash
./scripts/setup-local-ai.sh
```

That script repairs the mounted ComfyUI workspace permissions, installs the ComfyUI GGUF and LTX custom nodes, downloads the default Flux2 Klein and LTX-V 2B model assets, pulls the Ollama text models, starts the local runtimes, and checks the configured Telegram bot/chat. If you want the optional gated native LTX prompt-encoder assets, set `HF_TOKEN` in `.env.local` first.
