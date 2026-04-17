import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def prune_stale_queue_entries(queue_dir: Path, stale_after_seconds: float) -> None:
    cutoff = time.time() - stale_after_seconds
    for state_dir in (queue_dir / "pending", queue_dir / "active"):
        if not state_dir.exists():
            continue
        for path in state_dir.glob("*.json"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except FileNotFoundError:
                continue


def ensure_workspace(output_dir: str) -> tuple[Path, Path, Path, Path, Path, Path]:
    base = Path(output_dir)
    reports = base / "reports"
    handoffs = base / "handoffs"
    queues = base / "queues"
    approvals = base / "approvals"
    outbound = base / "outbound"
    intake = base / "intake"
    reports.mkdir(parents=True, exist_ok=True)
    handoffs.mkdir(parents=True, exist_ok=True)
    queues.mkdir(parents=True, exist_ok=True)
    approvals.mkdir(parents=True, exist_ok=True)
    outbound.mkdir(parents=True, exist_ok=True)
    intake.mkdir(parents=True, exist_ok=True)
    return reports, handoffs, queues, approvals, outbound, intake


def ensure_base_workspace(output_dir: str) -> tuple[Path, Path, Path]:
    base = Path(output_dir)
    intake = base / "intake"
    projects = base / "projects"
    intake.mkdir(parents=True, exist_ok=True)
    projects.mkdir(parents=True, exist_ok=True)
    return base, intake, projects


def slugify(value: str, max_length: int | None = None) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if max_length is not None and max_length > 0:
        slug = slug[:max_length].rstrip("-")
    return slug or "default"


def model_settings() -> dict[str, str]:
    manager_model = os.getenv("PICOCLAW_MANAGER_MODEL_NAME", "qwen2.5:7b")
    worker_model = os.getenv("PICOCLAW_WORKER_MODEL_NAME", "llama3.2:3b")
    master_model = os.getenv("PICOCLAW_MASTER_MODEL_NAME", manager_model)
    copywriter_model = os.getenv("PICOCLAW_COPYWRITER_MODEL_NAME", manager_model)
    fallback_model = os.getenv("PICOCLAW_MODEL_NAME", worker_model)
    model_endpoint = os.getenv("PICOCLAW_MODEL_ENDPOINT", "http://host.docker.internal:11434")

    return {
        "organization_name": os.getenv("ORGANIZATION_NAME", "Digital Marketing Assembly Line"),
        "model_endpoint": model_endpoint,
        "fallback_model": fallback_model,
        "master_model_name": master_model,
        "manager_model_name": manager_model,
        "worker_model_name": worker_model,
        "copywriter_model_name": copywriter_model,
        "copywriting_enabled": os.getenv("PICOCLAW_COPYWRITING_ENABLED", "true"),
        "copywriter_timeout_seconds": os.getenv("PICOCLAW_COPYWRITER_TIMEOUT_SECONDS", "180"),
        "copywriter_temperature": os.getenv("PICOCLAW_COPYWRITER_TEMPERATURE", "0.7"),
        "queue_dir": os.getenv("PICOCLAW_QUEUE_DIR", ""),
        "queue_poll_seconds": os.getenv("PICOCLAW_QUEUE_POLL_SECONDS", "0.25"),
        "queue_timeout_seconds": os.getenv("PICOCLAW_QUEUE_TIMEOUT_SECONDS", "1800"),
        "stage_wait_poll_seconds": os.getenv("PICOCLAW_STAGE_WAIT_POLL_SECONDS", "0.5"),
        "stage_wait_timeout_seconds": os.getenv("PICOCLAW_STAGE_WAIT_TIMEOUT_SECONDS", "1800"),
        "master_queue_name": os.getenv("PICOCLAW_MASTER_QUEUE_NAME", slugify(master_model)),
        "manager_queue_name": os.getenv("PICOCLAW_MANAGER_QUEUE_NAME", slugify(manager_model)),
        "worker_queue_name": os.getenv("PICOCLAW_WORKER_QUEUE_NAME", slugify(worker_model)),
        "copywriter_queue_name": os.getenv(
            "PICOCLAW_COPYWRITER_QUEUE_NAME", f"{slugify(copywriter_model)}-copywriter"
        ),
        "master_queue_max_concurrency": os.getenv("PICOCLAW_MASTER_QUEUE_MAX_CONCURRENCY", "1"),
        "manager_queue_max_concurrency": os.getenv("PICOCLAW_MANAGER_QUEUE_MAX_CONCURRENCY", "1"),
        "worker_queue_max_concurrency": os.getenv("PICOCLAW_WORKER_QUEUE_MAX_CONCURRENCY", "1"),
        "copywriter_queue_max_concurrency": os.getenv(
            "PICOCLAW_COPYWRITER_QUEUE_MAX_CONCURRENCY", "1"
        ),
        "visual_generation_enabled": os.getenv("PICOCLAW_VISUAL_GENERATION_ENABLED", "true"),
        "visual_batch_size": os.getenv("PICOCLAW_VISUAL_BATCH_SIZE", "24"),
        "visual_image_variants": os.getenv("PICOCLAW_VISUAL_IMAGE_VARIANTS", "1"),
        "visual_video_variants": os.getenv("PICOCLAW_VISUAL_VIDEO_VARIANTS", "1"),
        "visual_runtime_type": os.getenv("PICOCLAW_VISUAL_RUNTIME_TYPE", "comfyui"),
        "visual_model_endpoint": os.getenv(
            "PICOCLAW_VISUAL_MODEL_ENDPOINT", "http://local-visual-runtime:8188"
        ),
        "visual_checkpoint_name": os.getenv(
            "PICOCLAW_VISUAL_CHECKPOINT_NAME", "v1-5-pruned-emaonly.ckpt"
        ),
        "visual_workflow_path": os.getenv(
            "PICOCLAW_VISUAL_WORKFLOW_PATH", "/configs/workflows/flux-klein-image-workflow.json"
        ),
        "visual_image_runtime_type": os.getenv(
            "PICOCLAW_VISUAL_IMAGE_RUNTIME_TYPE",
            os.getenv("PICOCLAW_VISUAL_RUNTIME_TYPE", "comfyui"),
        ),
        "visual_image_model_endpoint": os.getenv(
            "PICOCLAW_VISUAL_IMAGE_MODEL_ENDPOINT",
            os.getenv("PICOCLAW_VISUAL_MODEL_ENDPOINT", "http://local-visual-runtime:8188"),
        ),
        "visual_image_workflow_path": os.getenv(
            "PICOCLAW_VISUAL_IMAGE_WORKFLOW_PATH",
            os.getenv(
                "PICOCLAW_VISUAL_WORKFLOW_PATH",
                "/configs/workflows/flux-klein-image-workflow.json",
            ),
        ),
        "visual_image_model_name": os.getenv(
            "PICOCLAW_VISUAL_IMAGE_MODEL_NAME",
            "flux-2-klein-9b-Q5_0.gguf",
        ),
        "visual_image_checkpoint_name": os.getenv(
            "PICOCLAW_VISUAL_IMAGE_CHECKPOINT_NAME",
            os.getenv("PICOCLAW_VISUAL_CHECKPOINT_NAME", "flux-2-klein-9b-Q5_0.gguf"),
        ),
        "visual_image_text_encoder_name": os.getenv(
            "PICOCLAW_VISUAL_IMAGE_TEXT_ENCODER_NAME",
            "qwen_3_8b_fp8mixed.safetensors",
        ),
        "visual_image_vae_name": os.getenv(
            "PICOCLAW_VISUAL_IMAGE_VAE_NAME",
            "flux2-vae.safetensors",
        ),
        "visual_video_runtime_type": os.getenv(
            "PICOCLAW_VISUAL_VIDEO_RUNTIME_TYPE",
            os.getenv("PICOCLAW_VISUAL_RUNTIME_TYPE", "comfyui"),
        ),
        "visual_video_model_endpoint": os.getenv(
            "PICOCLAW_VISUAL_VIDEO_MODEL_ENDPOINT",
            os.getenv("PICOCLAW_VISUAL_MODEL_ENDPOINT", "http://local-visual-runtime:8188"),
        ),
        "visual_video_workflow_path": os.getenv("PICOCLAW_VISUAL_VIDEO_WORKFLOW_PATH", ""),
        "visual_video_model_name": os.getenv(
            "PICOCLAW_VISUAL_VIDEO_MODEL_NAME",
            "ltxv-2b",
        ),
        "visual_video_frame_rate": os.getenv("PICOCLAW_VISUAL_VIDEO_FRAME_RATE", "25"),
        "visual_negative_prompt": os.getenv(
            "PICOCLAW_VISUAL_NEGATIVE_PROMPT",
            "low quality, blurry, distorted, watermark, text, logo",
        ),
        "visual_width": os.getenv("PICOCLAW_VISUAL_WIDTH", "1024"),
        "visual_height": os.getenv("PICOCLAW_VISUAL_HEIGHT", "1024"),
        "visual_steps": os.getenv("PICOCLAW_VISUAL_STEPS", "20"),
        "visual_cfg": os.getenv("PICOCLAW_VISUAL_CFG", "7.0"),
        "visual_sampler_name": os.getenv("PICOCLAW_VISUAL_SAMPLER_NAME", "euler"),
        "visual_scheduler": os.getenv("PICOCLAW_VISUAL_SCHEDULER", "normal"),
        "visual_timeout_seconds": os.getenv("PICOCLAW_VISUAL_TIMEOUT_SECONDS", "600"),
        "visual_video_duration_seconds": os.getenv(
            "PICOCLAW_VISUAL_VIDEO_DURATION_SECONDS", "6"
        ),
    }


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def append_process_log(output_dir: str, source: str, event: str, message: str) -> None:
    logs_dir = Path(output_dir) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "process-events.log"
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(f"{utc_now()} | {source} | {event} | pid={os.getpid()} | {message}\n")


def env_flag(value: str) -> bool:
    return value.strip().lower() not in {"0", "false", "no", "off", ""}


def normalize_phrase(value: str) -> str:
    normalized = (
        value.replace("“", '"')
        .replace("”", '"')
        .replace("’", "'")
        .replace("‘", "'")
    )
    normalized = normalized.strip().strip("\"'")
    return re.sub(r"\s+", " ", normalized.strip(" .")).strip()


def contains_any(text: str, terms: list[str]) -> bool:
    lowered = text.lower()
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])", lowered)
        for term in terms
    )


def campaign_product_name(active_campaign: dict[str, Any] | None) -> str:
    if not active_campaign:
        return ""
    return normalize_phrase(str(active_campaign.get("product_name", "")).strip())


def campaign_product_description(active_campaign: dict[str, Any] | None) -> str:
    if not active_campaign:
        return ""
    return normalize_phrase(str(active_campaign.get("product_description", "")).strip())


def campaign_brief_text(active_campaign: dict[str, Any] | None) -> str:
    if not active_campaign:
        return ""
    product_name = campaign_product_name(active_campaign)
    product_description = campaign_product_description(active_campaign)
    if product_name and product_description:
        return normalize_phrase(f"{product_name} {product_description}")
    legacy_brief = normalize_phrase(str(active_campaign.get("product_brief", "")).strip())
    if legacy_brief:
        return legacy_brief
    return product_name or product_description


def campaign_slug_value(active_campaign: dict[str, Any] | None) -> str:
    product_name = campaign_product_name(active_campaign)
    if product_name:
        return product_name
    brief = campaign_brief_text(active_campaign)
    if brief:
        return brief
    return "campaign"


def campaign_file_slug(active_campaign: dict[str, Any] | None) -> str:
    return slugify(campaign_slug_value(active_campaign), max_length=80)


def project_id_value(active_campaign: dict[str, Any] | None = None, created_at: str | None = None) -> str:
    timestamp = (created_at or utc_now()).replace("-", "").replace(":", "")
    normalized_timestamp = re.sub(r"[^0-9tTzZ]", "", timestamp).lower()
    return f"{normalized_timestamp}-{campaign_file_slug(active_campaign)}"


def load_active_project_record(intake_dir: Path) -> dict[str, Any] | None:
    project_path = intake_dir / "active-project.json"
    if not project_path.exists():
        return None
    return load_json(str(project_path))


def project_relative_path_value(project_record: dict[str, Any] | None) -> str:
    if not project_record:
        return ""
    relative_path = str(project_record.get("project_relative_path", "")).strip()
    if relative_path:
        return relative_path
    project_slug = str(project_record.get("project_slug", "")).strip()
    if project_slug:
        return str(Path("projects") / project_slug)
    project_id = str(project_record.get("project_id", "")).strip()
    if project_id:
        return str(Path("projects") / slugify(project_id, max_length=120))
    return ""


def write_active_project_record(
    intake_dir: Path,
    projects_dir: Path,
    active_campaign: dict[str, Any] | None,
    existing_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    created_at = str((existing_record or {}).get("created_at") or utc_now())
    project_id = str((existing_record or {}).get("project_id") or project_id_value(active_campaign, created_at))
    project_slug = slugify(project_id, max_length=120)
    project_relative_path = str((existing_record or {}).get("project_relative_path") or Path("projects") / project_slug)
    project_root = Path(projects_dir.parent) / project_relative_path
    project_root.mkdir(parents=True, exist_ok=True)

    project_record = {
        "project_id": project_id,
        "project_slug": project_slug,
        "project_relative_path": project_relative_path,
        "project_root": str(project_root),
        "created_at": created_at,
        "campaign_brief": campaign_brief_text(active_campaign),
        "product_name": campaign_product_name(active_campaign),
        "source": str((active_campaign or {}).get("source", "")),
    }
    if active_campaign:
        project_record["active_campaign"] = active_campaign

    write_json(intake_dir / "active-project.json", project_record)
    project_intake_dir = project_root / "intake"
    project_intake_dir.mkdir(parents=True, exist_ok=True)
    if active_campaign:
        write_json(project_intake_dir / "current-brief.json", active_campaign)
    write_json(project_root / "project.json", project_record)
    return project_record


def resolve_project_workspace(
    output_dir: str,
    require_active_project: bool = False,
) -> tuple[Path, dict[str, Any] | None, dict[str, Any] | None]:
    base_dir, intake_dir, projects_dir = ensure_base_workspace(output_dir)
    active_campaign = load_active_campaign(intake_dir)
    active_project = load_active_project_record(intake_dir)

    if active_project:
        relative_path = project_relative_path_value(active_project)
        if relative_path:
            project_root = base_dir / relative_path
        else:
            project_root = projects_dir / slugify(
                str(active_project.get("project_slug") or active_project.get("project_id") or "project"),
                max_length=120,
            )
        project_root.mkdir(parents=True, exist_ok=True)
        project_intake_dir = project_root / "intake"
        project_intake_dir.mkdir(parents=True, exist_ok=True)
        if active_campaign:
            write_json(project_intake_dir / "current-brief.json", active_campaign)
        elif active_project.get("active_campaign"):
            active_campaign = active_project.get("active_campaign")
        if active_campaign:
            refreshed_record = write_active_project_record(
                intake_dir,
                projects_dir,
                active_campaign,
                existing_record={
                    **active_project,
                    "project_root": str(project_root),
                    "project_relative_path": relative_path or str(Path("projects") / project_root.name),
                },
            )
            return project_root, active_campaign, refreshed_record
        return project_root, active_campaign, active_project

    if active_campaign:
        project_record = write_active_project_record(intake_dir, projects_dir, active_campaign)
        return Path(project_record["project_root"]), active_campaign, project_record

    if require_active_project:
        raise ValueError("no active marketing project found in workspace/intake/current-brief.json")

    return Path(output_dir), None, None


def marketing_brief(handoff: dict[str, Any]) -> str:
    brief = campaign_brief_text(handoff.get("active_campaign", {}))
    if brief:
        return brief
    return "AI-powered offer for lead generation and customer conversion."


def product_display_name(value: str) -> str:
    candidate = normalize_phrase(value)
    if candidate.islower() and " " not in candidate:
        return candidate.capitalize()
    return candidate


def hashtagify(value: str) -> str:
    tokens = [token.capitalize() for token in slugify(value).split("-") if token]
    return f"#{''.join(tokens)}" if tokens else "#Product"


def cta_token(value: str) -> str:
    token = slugify(value).split("-")[0].upper()
    return token if len(token) >= 3 else "INFO"


def infer_campaign_category(brief: str) -> str:
    business_terms = [
        "ai",
        "automation",
        "appointment setter",
        "sms",
        "lead",
        "leads",
        "qualification",
        "qualify",
        "booked",
        "booking",
        "pipeline",
        "inbound",
        "crm",
        "workflow",
        "follow-up",
        "follow up",
        "conversion",
        "saas",
        "agency",
    ]
    music_terms = [
        "clarinet",
        "saxophone",
        "guitar",
        "violin",
        "cello",
        "flute",
        "trumpet",
        "trombone",
        "drums",
        "piano",
        "keyboard",
        "music",
        "musician",
        "band",
        "orchestra",
        "rehearsal",
        "lesson",
        "woodwind",
    ]
    custom_parts_terms = [
        "3d part",
        "3d parts",
        "3d printed",
        "replacement part",
        "replacement parts",
        "custom part",
        "custom parts",
        "adapter",
        "adapters",
        "fixture",
        "fixtures",
        "jig",
        "jigs",
        "tooling",
        "prototype",
        "prototyping",
    ]
    retail_terms = [
        "store",
        "retail",
        "streetwear",
        "apparel",
        "hoodie",
        "hoodies",
        "graphic tee",
        "graphic tees",
        "footwear",
        "skate",
        "skateboard",
        "skateboards",
        "snowboard",
        "snowboards",
        "sneaker",
        "sneakers",
        "outerwear",
        "accessories",
        "fashion",
        "clothing",
        "boutique",
    ]
    lowered = brief.lower()
    if contains_any(lowered, business_terms):
        return "b2b-automation"
    if contains_any(lowered, music_terms):
        return "music-instrument"
    if contains_any(lowered, custom_parts_terms):
        return "custom-fabrication"
    if contains_any(lowered, retail_terms):
        return "retail-lifestyle"
    return "general-product"


def derive_campaign_profile(
    brief: str,
    product_name: str | None = None,
    product_description: str | None = None,
) -> dict[str, str]:
    cleaned_brief = normalize_phrase(brief)
    cleaned_description = normalize_phrase(product_description or "")
    profile_context = normalize_phrase(
        " ".join(part for part in [cleaned_brief, cleaned_description] if part)
    )
    lowered = profile_context.lower()
    category = infer_campaign_category(profile_context or cleaned_brief)

    audience = "buyers"
    audience_match = re.search(r"\bfor\s+([^.,;:\n]+)", profile_context, flags=re.IGNORECASE)
    if audience_match:
        audience = normalize_phrase(audience_match.group(1))

    product = normalize_phrase(product_name or "")
    if not product:
        product = cleaned_brief
        split_match = re.search(r"\bfor\s+[^.,;]+", cleaned_brief, flags=re.IGNORECASE)
        if split_match:
            product = normalize_phrase(cleaned_brief[: split_match.start()])
        product = product or cleaned_brief

    product = product or cleaned_brief
    product_display = product_display_name(product)
    response_token = cta_token(product_display)

    if category == "b2b-automation":
        if audience == "buyers":
            audience = "sales and marketing teams"
        pain_point = "slow response time and lost inbound demand"
        if "appointment setter" in lowered:
            pain_point = "slow lead response and missed booked jobs"
        elif "lead" in lowered:
            pain_point = "lead leakage and weak follow-up"

        mechanism = "automation that responds fast and keeps leads moving"
        if "sms" in lowered:
            mechanism = "instant SMS follow-up that keeps leads engaged"
        if "qualification" in lowered:
            mechanism += " while qualifying serious buyers"

        cta = f"DM us to see how {product.lower()} helps {audience}."
        hashtags = ["#LeadGeneration", "#MarketingAutomation", "#AIForBusiness"]
        if "roof" in lowered or "roofing" in lowered:
            cta = "DM ROOF to see the booking flow and qualification script."
            hashtags = [
                "#RoofingBusiness",
                "#HomeServicesMarketing",
                "#LeadGeneration",
                "#SMSAutomation",
            ]
        desired_outcome = "faster replies, better qualification, and more booked conversations"
        value_proposition = f"{product_display} helps {audience} solve {pain_point} with a tighter follow-up system."
        buying_trigger = "Need faster response and cleaner qualification."
        keyword_focus = [
            product_display,
            f"{audience} lead response",
            "marketing automation",
        ]
        supporting_keywords = [
            "follow-up workflow",
            "pipeline conversion",
            "qualification process",
        ]
        content_angle = "speed-to-lead and conversion efficiency"
    elif category == "music-instrument":
        if audience == "buyers":
            audience = "music students, parents, band directors, and working players"
        pain_point = "generic instruments can make tone, response, and practice confidence harder than they need to be"
        mechanism = "warm tone, dependable response, and a playing experience that feels encouraging"
        cta = f"Reply {response_token} if you want pricing, specs, or a demo clip."
        hashtags = [hashtagify(product_display), "#Woodwinds", "#BandLife", "#MusicEducation"]
        desired_outcome = "more confident rehearsals, more rewarding practice sessions, and stronger word of mouth"
        value_proposition = (
            f"{product_display} should be positioned around tone, response, and the kind of feel that makes players want to keep practicing."
        )
        buying_trigger = "Need an instrument that feels trustworthy, sounds good early, and supports steady progress."
        keyword_focus = [
            product_display,
            f"{product.lower()} for students",
            f"{product.lower()} buying guide",
        ]
        supporting_keywords = [
            f"{product.lower()} tone",
            "woodwind practice confidence",
            "band instrument upgrade",
        ]
        content_angle = "tone, playability, and practice confidence"
    elif category == "custom-fabrication":
        if audience in {"buyers", "tools"}:
            audience = "tool makers, repair shops, and serious DIY builders"
        pain_point = (
            "off-the-shelf parts often fail to fit older, modified, or niche tools, which leads to downtime and awkward workarounds"
        )
        mechanism = (
            "custom-fit replacement parts, adapters, and short-run prototypes built around the exact fit problem"
        )
        cta = f"Reply {response_token} if you want a fit check, quote, or sample workflow."
        hashtags = [hashtagify(product_display), "#CustomManufacturing", "#Tooling", "#3DPrinting"]
        desired_outcome = "less downtime, better fit, faster iteration, and more confidence before production"
        value_proposition = (
            f"{product_display} should be positioned around exact-fit use cases, faster problem solving, and the easiest next step to get a quote or fit check."
        )
        buying_trigger = "Need a part that fits the tool correctly without waiting on a large custom manufacturing run."
        keyword_focus = [
            product_display,
            f"{product.lower()} for tools",
            f"custom {product.lower()}",
        ]
        supporting_keywords = [
            "custom replacement parts",
            "tool repair parts",
            "rapid prototyping for tools",
        ]
        content_angle = "exact-fit parts, downtime reduction, and rapid prototyping"
    elif category == "retail-lifestyle":
        audience = "skaters, snowboarders, sneaker shoppers, and streetwear-focused customers"
        pain_point = (
            "shoppers bounce when retail content feels generic, misses the culture, or fails to show what is actually worth checking out"
        )
        mechanism = (
            "new drops, curated outfits, hardgoods, and culture-led recommendations that connect product details to real sessions and everyday wear"
        )
        cta = f"Shop the latest {product_display} picks online or stop in for the newest drop."
        hashtags = [hashtagify(product_display), "#Streetwear", "#Skateboarding", "#Snowboarding"]
        desired_outcome = (
            "more product curiosity, stronger store traffic, and more shoppers acting on specific items or collections"
        )
        value_proposition = (
            f"{product_display} should be marketed through concrete product drops, outfit ideas, gear setups, and the culture around skating, snowboarding, and streetwear."
        )
        buying_trigger = "Need a store with the right mix of apparel, footwear, hardgoods, and credible culture."
        keyword_focus = [
            product_display,
            f"{product.lower()} streetwear",
            f"{product.lower()} skate and snow gear",
        ]
        supporting_keywords = [
            "new drops",
            "skate style",
            "snow gear and apparel",
        ]
        content_angle = "product curation, culture, and specific gear or outfit use cases"
    else:
        if audience == "buyers":
            audience = "prospective customers"
        pain_point = "buyers struggle to see why the product matters or what makes it worth choosing"
        mechanism = "clear benefit-led positioning, simple proof points, and a message people can repeat"
        cta = f"Reply if you want the {product_display} details, pricing, or availability."
        hashtags = [hashtagify(product_display), "#ProductMarketing", "#BrandStory", "#CustomerDiscovery"]
        desired_outcome = "more curiosity, more qualified clicks, and more product inquiries"
        value_proposition = (
            f"{product_display} should be presented around the clearest reason to care, the easiest-to-understand benefit, and a low-friction next step."
        )
        buying_trigger = "Need a clearer reason to trust and choose the product."
        keyword_focus = [
            product_display,
            f"{product.lower()} review",
            f"why choose {product.lower()}",
        ]
        supporting_keywords = [
            "product benefits",
            "buying guide",
            "customer use cases",
        ]
        content_angle = "clear product value and buyer trust"

    return {
        "brief": cleaned_brief,
        "product_description": cleaned_description,
        "category": category,
        "product": product,
        "product_display": product_display,
        "audience": audience,
        "pain_point": pain_point,
        "mechanism": mechanism,
        "desired_outcome": desired_outcome,
        "value_proposition": value_proposition,
        "buying_trigger": buying_trigger,
        "cta": cta,
        "hashtags": " ".join(hashtags),
        "keyword_focus": keyword_focus,
        "supporting_keywords": supporting_keywords,
        "content_angle": content_angle,
    }


def campaign_research_pack(profile: dict[str, str]) -> dict[str, Any]:
    category = profile["category"]
    product = profile["product_display"]
    audience = profile["audience"]

    if category == "music-instrument":
        return {
            "persona_pack": [
                {
                    "segment": "Student progression buyer",
                    "who": "Parents and students comparing first serious instrument upgrades",
                    "pain": "Worry about buying an instrument that feels discouraging or sounds thin early on",
                    "buying_trigger": "Need a dependable next-step instrument that rewards practice",
                },
                {
                    "segment": "Program recommender",
                    "who": "Band directors and teachers recommending instruments to families",
                    "pain": "Need something they can recommend with confidence for tone and response",
                    "buying_trigger": "Need trustworthy response and a good first impression in rehearsal",
                },
            ],
            "competitor_gap_report": [
                "Competitors often lean too hard on specs and not enough on player feel, tone, and confidence.",
                "Most listings under-explain why response and comfort matter to student retention and word of mouth.",
                "There is room for demo-led content that helps families hear and feel the difference faster.",
            ],
            "content_pillars": [
                "Tone and response",
                "Practice confidence",
                "Teacher and parent trust",
                "Upgrade decision guidance",
            ],
            "proof_points": [
                "Dependable response and easier early playability",
                "Messaging built around tone, feel, and real practice outcomes",
                "Low-friction next step for specs, pricing, or demo requests",
            ],
            "objections": [
                "Will the instrument feel too advanced or unforgiving?",
                "How do I know it is worth the upgrade?",
                "Can I trust the tone and response without hearing it first?",
            ],
        }

    if category == "custom-fabrication":
        return {
            "persona_pack": [
                {
                    "segment": "Repair and maintenance buyer",
                    "who": "Repair shops and technicians trying to replace discontinued or awkward-fit parts",
                    "pain": "Off-the-shelf parts do not fit and create repeat bench time",
                    "buying_trigger": "Need an exact-fit part quickly to get the tool back into service",
                },
                {
                    "segment": "Prototype and product builder",
                    "who": "Tool makers and serious builders validating new attachments, adapters, or fixtures",
                    "pain": "Machining every iteration is too slow or expensive",
                    "buying_trigger": "Need rapid prototypes or short-run parts before committing to full production",
                },
            ],
            "competitor_gap_report": [
                "Competitors often say 'custom' without showing exact-fit use cases, turnaround expectations, or part examples.",
                "Most offers under-explain material choices, tolerance tradeoffs, and where 3D parts are strongest.",
                "There is room for clearer education around repair, replacement, adapters, and prototype-to-production workflows.",
            ],
            "content_pillars": [
                "Exact-fit replacements",
                "Downtime reduction",
                "Prototype-to-production workflow",
                "Material and durability tradeoffs",
            ],
            "proof_points": [
                "Custom-fit parts for niche, modified, or discontinued tools",
                "Faster prototype cycles before committing to expensive production methods",
                "Small-batch runs for adapters, fixtures, and replacement components",
            ],
            "objections": [
                "Will the part actually fit my tool or model?",
                "Will a 3D-printed part hold up for the intended use?",
                "Is custom fabrication worth it compared with patching or replacing the whole tool?",
            ],
        }

    if category == "retail-lifestyle":
        return {
            "persona_pack": [
                {
                    "segment": "Streetwear drop watcher",
                    "who": "Shoppers who follow new apparel, footwear, and accessory releases",
                    "pain": "Retail content often shows product without explaining why the drop is worth attention",
                    "buying_trigger": "Need a clear reason to check out the release before sizes or stock disappear",
                },
                {
                    "segment": "Skate and snow gear buyer",
                    "who": "Customers shopping boards, boots, bindings, outerwear, and setup upgrades",
                    "pain": "Hardgoods and apparel are often marketed separately instead of as a full session-ready setup",
                    "buying_trigger": "Need a store that can help with both style and gear decisions",
                },
            ],
            "competitor_gap_report": [
                "Competitors often post generic lifestyle shots without telling shoppers what specific item, collection, or setup is worth buying.",
                "Most retail content underuses staff knowledge, culture, and product curation as trust signals.",
                "There is room for content that connects apparel, footwear, accessories, and hardgoods into a complete use case.",
            ],
            "content_pillars": [
                "New drops and standout products",
                "Outfit and setup curation",
                "Skate and snow credibility",
                "Shopping confidence online and in-store",
            ],
            "proof_points": [
                "Recognizable brands plus in-house pieces at accessible prices",
                "A mix of apparel, footwear, accessories, skateboards, snowboards, and setup essentials",
                "Culture-led store experience, fast shipping, easy returns, and web-only releases",
            ],
            "objections": [
                "Is this just generic retail, or does the store actually understand the culture?",
                "Can I trust the selection and sizing enough to order online?",
                "Will I find both the look and the gear I actually need in one place?",
            ],
        }

    if category == "b2b-automation":
        return {
            "persona_pack": [
                {
                    "segment": "Revenue operator",
                    "who": audience,
                    "pain": "Leads cool off before the team responds consistently",
                    "buying_trigger": "Need faster follow-up and cleaner qualification",
                },
                {
                    "segment": "Owner-operator",
                    "who": "Small business owner tracking every inbound lead manually",
                    "pain": "Follow-up is inconsistent when the team gets busy",
                    "buying_trigger": "Need booked conversations without adding admin overhead",
                },
            ],
            "competitor_gap_report": [
                "Competitors promise automation but rarely explain the handoff, qualification, and booking flow clearly.",
                "There is room for more concrete proof around speed-to-lead and conversation quality.",
                "Most messaging still sounds like software features, not operator outcomes.",
            ],
            "content_pillars": [
                "Speed-to-lead",
                "Qualification quality",
                "Booked conversations",
                "Workflow visibility",
            ],
            "proof_points": [
                "Faster first response without manual inbox triage",
                "Cleaner qualification before sales time gets spent",
                "More booked conversations from the same inbound demand",
            ],
            "objections": [
                "Will this create junk conversations or better ones?",
                "How much setup is required to make it useful?",
                "Will it fit the current follow-up process?",
            ],
        }

    return {
        "persona_pack": [
            {
                "segment": "Primary buyer",
                "who": audience,
                "pain": profile["pain_point"],
                "buying_trigger": profile["buying_trigger"],
            }
        ],
        "competitor_gap_report": [
            "Competitors are likely underselling the product with weak differentiation.",
            "There is room for clearer benefit framing and proof-led positioning.",
            "The market likely needs simpler education around why the offer matters.",
        ],
        "content_pillars": [
            "Reason to care",
            "Proof and trust",
            "Use cases",
            "Next-step CTA",
        ],
        "proof_points": [
            "Clear product benefit framing",
            "Simple proof points buyers can repeat",
            "Low-friction next step to learn more",
        ],
        "objections": [
            "Why is this worth choosing over alternatives?",
            "What makes this credible or trustworthy?",
            "How do I know it fits my situation?",
        ],
    }


def asset_stage_for_platform(platform: str) -> str:
    if platform in {"LinkedIn", "Facebook"}:
        return "Problem aware"
    if platform == "X":
        return "Problem aware to solution aware"
    if platform == "Email":
        return "Solution aware"
    if platform == "Website Blog":
        return "Research and comparison"
    if platform == "YouTube Shorts / Reels":
        return "Problem aware"
    return "Feedback and objection discovery"


def asset_message_pillar(blueprint: dict[str, str], research_pack: dict[str, Any], index: int) -> str:
    pillars = research_pack["content_pillars"]
    return pillars[index % len(pillars)]


def asset_proof_point(blueprint: dict[str, str], research_pack: dict[str, Any], index: int) -> str:
    proof_points = research_pack["proof_points"]
    return proof_points[index % len(proof_points)]


def asset_objection(profile: dict[str, str], research_pack: dict[str, Any], index: int) -> str:
    objections = research_pack["objections"]
    if objections:
        return objections[index % len(objections)]
    return f"Why should {profile['audience']} believe this claim?"


def asset_visual_direction(profile: dict[str, str], blueprint: dict[str, str]) -> str:
    category = profile["category"]
    platform = blueprint["platform"]
    if category == "custom-fabrication":
        if platform == "YouTube Shorts / Reels":
            return "Show the tool problem first, then the custom-fit part, then the installed result."
        return "Use before-and-after visuals, tool close-ups, and fit-specific part examples."
    if category == "retail-lifestyle":
        if platform == "YouTube Shorts / Reels":
            return "Show the product up close, then the full fit or setup, then one detail that makes the pickup worth it."
        return "Use product close-ups, fit shots, gear setups, store energy, and item-specific visuals."
    if category == "music-instrument":
        return "Use close-ups, demo moments, rehearsal context, and feel-oriented imagery."
    if category == "b2b-automation":
        return "Use workflow screenshots, handoff states, and before/after response timelines."
    return "Use product context, outcome-led visuals, and one concrete use-case example."


def asset_primary_hook(profile: dict[str, str], blueprint: dict[str, str], proof_point: str) -> str:
    if profile["category"] == "custom-fabrication":
        return f"Lead with the exact-fit problem, then anchor on {proof_point.lower()}."
    if profile["category"] == "retail-lifestyle":
        return f"Lead with the item or collection worth checking out, then anchor on {proof_point.lower()}."
    if profile["category"] == "music-instrument":
        return f"Lead with player feel, then support it with {proof_point.lower()}."
    if profile["category"] == "b2b-automation":
        return f"Lead with the speed-to-lead pain, then support it with {proof_point.lower()}."
    return f"Lead with the buyer pain, then support it with {proof_point.lower()}."


def scaling_monthly_themes(profile: dict[str, str], research_pack: dict[str, Any]) -> list[dict[str, Any]]:
    pillars = research_pack["content_pillars"]
    if profile["category"] == "custom-fabrication":
        themes = [
            "Exact-fit replacement education",
            "Prototype-to-production proof",
            "Durability, materials, and buyer trust",
        ]
    elif profile["category"] == "music-instrument":
        themes = [
            "Tone and response education",
            "Practice confidence and upgrade stories",
            "Teacher trust and buyer confidence",
        ]
    elif profile["category"] == "retail-lifestyle":
        themes = [
            "New drops and product picks",
            "Fit checks and setup combinations",
            "Seasonal gear, gifting, and buying confidence",
        ]
    elif profile["category"] == "b2b-automation":
        themes = [
            "Speed-to-lead wins",
            "Qualification quality and workflow clarity",
            "Conversion proof and operator confidence",
        ]
    else:
        themes = [
            "Problem education",
            "Proof and comparison",
            "Decision confidence",
        ]
    return [
        {
            "month": f"Month {index + 1}",
            "theme": theme,
            "priority_pillars": pillars[index : index + 2] if len(pillars) > 1 else pillars,
        }
        for index, theme in enumerate(themes)
    ]


def scaling_slot_angle(
    profile: dict[str, str],
    blueprint: dict[str, str],
    pillar: str,
    proof_point: str,
    day_index: int,
) -> str:
    angle_type = ["education", "proof", "objection", "comparison", "use-case"][day_index % 5]
    if profile["category"] == "custom-fabrication":
        return f"{angle_type.title()} angle around {pillar.lower()} using {proof_point.lower()}."
    if profile["category"] == "retail-lifestyle":
        return f"{angle_type.title()} angle around {pillar.lower()} tied to a specific product, collection, or setup."
    if profile["category"] == "music-instrument":
        return f"{angle_type.title()} angle around {pillar.lower()} with a player-focused proof point."
    if profile["category"] == "b2b-automation":
        return f"{angle_type.title()} angle around {pillar.lower()} with an operator outcome."
    return f"{angle_type.title()} angle around {pillar.lower()} and the clearest reason to care."


def build_scaling_plan(
    profile: dict[str, str],
    research_pack: dict[str, Any],
    upstream_artifacts: dict[str, Any],
    ai_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    blueprints = content_asset_blueprints(profile)
    monthly_themes = scaling_monthly_themes(profile, research_pack)
    experiment_backlog = upstream_artifacts.get("experiment_backlog", [])
    daily_schedule = []
    scaled_assets = []

    for day_index in range(90):
        month_theme = monthly_themes[min(day_index // 30, len(monthly_themes) - 1)]
        platform_deliverables = []
        for blueprint_index, blueprint in enumerate(blueprints):
            pillar = research_pack["content_pillars"][(day_index + blueprint_index) % len(research_pack["content_pillars"])]
            proof_point = research_pack["proof_points"][(day_index + blueprint_index) % len(research_pack["proof_points"])]
            objection = research_pack["objections"][(day_index + blueprint_index) % len(research_pack["objections"])]
            platform_deliverables.append(
                {
                    "day_label": f"Day {day_index + 1}",
                    "platform": blueprint["platform"],
                    "asset_id": blueprint["asset_id"],
                    "goal": blueprint["goal"],
                    "content_type": blueprint["content_type"],
                    "distribution_location": blueprint["distribution_location"],
                    "message_pillar": pillar,
                    "proof_point": proof_point,
                    "objection_to_address": objection,
                    "headline_angle": scaling_slot_angle(
                        profile,
                        blueprint,
                        pillar,
                        proof_point,
                        day_index,
                    ),
                    "creative_direction": asset_visual_direction(profile, blueprint),
                    "cta": profile["cta"],
                    "experiment_to_reuse": experiment_backlog[day_index % len(experiment_backlog)] if experiment_backlog else "",
                }
            )
            scaled_asset = generate_scaled_asset(
                day_index=day_index,
                month_theme=month_theme,
                deliverable=platform_deliverables[-1],
                profile=profile,
            )
            scaled_assets.append(
                generate_asset_copy(
                    "09-content-scaling",
                    scaled_asset,
                    profile,
                    ai_context,
                )
            )
        daily_schedule.append(
            {
                "day": f"Day {day_index + 1}",
                "month": month_theme["month"],
                "theme": month_theme["theme"],
                "platform_deliverables": platform_deliverables,
            }
        )

    visual_generation_plan = build_visual_generation_plan(
        scaled_assets,
        profile,
        (ai_context or {}).get("settings") or model_settings(),
    )

    return {
        "scale_strategy": {
            "duration_days": 90,
            "daily_platform_count": len(blueprints),
            "total_planned_assets": 90 * len(blueprints),
            "goal": "Maintain daily posting volume for three months across every active platform.",
        },
        "monthly_themes": monthly_themes,
        "platform_scaling_targets": [
            {
                "platform": blueprint["platform"],
                "content_type": blueprint["content_type"],
                "days_scheduled": 90,
                "primary_goal": blueprint["goal"],
                "repurposing_rule": f"Reuse winning {blueprint['platform']} hooks from analytics and rotate through the content pillars.",
            }
            for blueprint in blueprints
        ],
        "daily_content_schedule": daily_schedule,
        "scaled_asset_bundle": scaled_assets,
        "visual_generation_plan": visual_generation_plan,
        "repurposing_rules": [
            "Turn the strongest weekly LinkedIn post into an email and a short-form script.",
            "Pull recurring objections from community channels into the next week of educational posts.",
            "Promote the best-performing hooks across adjacent platforms before inventing a new angle.",
        ],
    }


def build_distribution_content(handoff: dict[str, Any]) -> dict[str, str]:
    published_assets = handoff.get("artifacts", {}).get("published_asset_bundle", [])
    if published_assets:
        primary = next(
            (asset for asset in published_assets if asset.get("platform") == "LinkedIn"),
            published_assets[0],
        )
        thread_asset = next(
            (asset for asset in published_assets if asset.get("platform") == "X"),
            published_assets[0],
        )
        email_asset = next(
            (asset for asset in published_assets if asset.get("platform") == "Email"),
            published_assets[0],
        )
        return {
            "primary_social_caption": primary.get("final_copy", ""),
            "thread_or_carousel_outline": thread_asset.get("final_copy", ""),
            "hashtags_and_cta": email_asset.get("final_copy", ""),
        }

    profile = derive_campaign_profile(marketing_brief(handoff))
    product = profile["product"]
    audience = profile["audience"]
    pain_point = profile["pain_point"]
    mechanism = profile["mechanism"]
    cta = profile["cta"]
    hashtags = profile["hashtags"]

    caption = (
        f"{audience.capitalize()} lose revenue when {pain_point}. "
        f"{product} fixes that with {mechanism}. "
        f"That means faster replies, cleaner qualification, and more booked conversations without extra admin time. "
        f"{cta}"
    )

    thread = "\n".join(
        [
            f"1. Hook: Most {audience} do not have a lead problem. They have a speed-to-lead problem.",
            f"2. Problem: When follow-up is delayed, prospects cool off and the pipeline gets expensive fast.",
            f"3. Solution: {product} uses {mechanism} so every inbound inquiry gets handled right away.",
            "4. Proof angle: highlight fewer missed opportunities, tighter qualification, and more booked calls or site visits.",
            f"5. CTA: {cta}",
        ]
    )

    supporting_copy = (
        f"CTA: {cta}\n"
        f"Hashtags: {hashtags}\n"
        "Suggested visual: before/after workflow showing manual follow-up vs automated response and booking."
    )

    return {
        "primary_social_caption": caption,
        "thread_or_carousel_outline": thread,
        "hashtags_and_cta": supporting_copy,
    }


def render_scaled_reference_copy(
    asset: dict[str, Any], profile: dict[str, str], month_theme: dict[str, Any]
) -> str:
    platform = asset["platform"]
    product = profile["product_display"]
    hashtags = profile["hashtags"]
    cta = asset["cta"]
    theme = month_theme["theme"]
    pillar = asset["message_pillar"]
    proof_point = asset["proof_points"][0]
    objection = asset["objection_to_address"]
    headline = asset["headline"]
    experiment = asset.get("experiment_to_reuse", "")

    if platform == "LinkedIn":
        return (
            f"{headline}\n\n"
            f"{theme} works best when the message leads with {pillar.lower()}. "
            f"Show a concrete example like {proof_point.lower()}, then handle the buyer hesitation around {objection.lower()}.\n\n"
            f"Use this post to make the result feel practical, specific, and easy to act on. "
            f"{cta}\n\n{hashtags}"
        )
    if platform == "X":
        return "\n".join(
            [
                f"1/ {headline}",
                f"2/ The angle today is {pillar.lower()} because that is where attention turns into buying intent.",
                f"3/ Proof point: {proof_point}.",
                f"4/ Objection to answer: {objection}.",
                f"5/ Reuse this learning where it fits: {experiment or 'Carry forward the strongest hook from analytics.'}",
                f"6/ {cta}",
            ]
        )
    if platform == "Facebook":
        return (
            f"{headline}\n\n"
            f"When buyers are dealing with {objection.lower()}, the post should make the use case feel obvious. "
            f"Lead with {proof_point.lower()} and tie it back to {pillar.lower()} so the reader can picture the outcome.\n\n"
            f"{cta}\n{hashtags}"
        )
    if platform == "Email":
        return (
            f"Subject: {headline}\n\n"
            f"This email is part of the {theme.lower()} push.\n\n"
            f"Lead with the buyer situation, explain {proof_point.lower()}, and make sure the copy resolves the concern around {objection.lower()}. "
            f"Close by reinforcing {pillar.lower()} and asking for the next step.\n\n"
            f"{cta}"
        )
    if platform == "Website Blog":
        return (
            f"Title: {headline}\n"
            f"- Theme: {theme}\n"
            f"- Section 1: Why buyers care about {pillar.lower()}\n"
            f"- Section 2: Real example or proof point: {proof_point}\n"
            f"- Section 3: Address the objection: {objection}\n"
            f"- Section 4: Repurpose angle from analytics: {experiment or 'Use the highest-performing hook.'}\n"
            f"- Section 5: CTA and next step\n"
            f"CTA: {cta}"
        )
    if platform == "YouTube Shorts / Reels":
        return (
            f"Hook: {headline}\n"
            f"Scene 1: Show the problem behind {objection.lower()}.\n"
            f"Scene 2: Prove the point with {proof_point.lower()}.\n"
            f"Scene 3: Connect it to {pillar.lower()} and show the result.\n"
            f"Close: {cta}"
        )
    return (
        f"{headline}\n\n"
        f"We are building around {theme.lower()} today.\n\n"
        f"Start a conversation about {pillar.lower()}, reference {proof_point.lower()}, and ask the community how they evaluate {objection.lower()}.\n\n"
        f"{cta}"
    )


def generate_scaled_asset(
    day_index: int,
    month_theme: dict[str, Any],
    deliverable: dict[str, Any],
    profile: dict[str, str],
) -> dict[str, Any]:
    asset = {
        "asset_id": f"{deliverable['asset_id']}-day-{day_index + 1:03d}",
        "platform": deliverable["platform"],
        "content_type": deliverable["content_type"],
        "headline": f"{deliverable['day_label']}: {deliverable['headline_angle']}",
        "distribution_location": deliverable["distribution_location"],
        "goal": deliverable["goal"],
        "objective": deliverable["goal"],
        "publish_window": deliverable["day_label"],
        "message_pillar": deliverable["message_pillar"],
        "proof_points": [deliverable["proof_point"]],
        "objection_to_address": deliverable["objection_to_address"],
        "visual_direction": deliverable["creative_direction"],
        "editorial_notes": (
            f"Month theme: {month_theme['theme']}. "
            f"Repurpose cue: {deliverable.get('experiment_to_reuse', '') or 'Use the strongest nearby winning angle.'}"
        ),
        "cta": deliverable["cta"],
        "buyer_journey_stage": "Scaling calendar execution",
        "final_copy": "",
        "month": month_theme["month"],
        "theme": month_theme["theme"],
        "source_asset_id": deliverable["asset_id"],
        "experiment_to_reuse": deliverable.get("experiment_to_reuse", ""),
    }
    asset["final_copy"] = render_scaled_reference_copy(asset, profile, month_theme)
    asset["copy_generation"] = {
        "source": "scaling-template",
        "model_name": "",
        "queue_name": "",
        "fallback_reason": "",
    }
    return asset


def visual_asset_type(asset: dict[str, Any]) -> str:
    if asset.get("platform") == "YouTube Shorts / Reels":
        return "video"
    return "image"


def visual_file_extension(asset_type: str) -> str:
    if asset_type == "video":
        return ".mp4"
    return ".png"


def build_visual_prompt(asset: dict[str, Any], profile: dict[str, str]) -> str:
    proof_point = "; ".join(asset.get("proof_points", []))
    return (
        f"Create a {visual_asset_type(asset)} asset for {asset['platform']} promoting {profile['product_display']}. "
        f"Theme: {asset.get('theme', '')}. "
        f"Headline angle: {asset['headline']}. "
        f"Message pillar: {asset.get('message_pillar', '')}. "
        f"Proof point: {proof_point}. "
        f"Objection to resolve: {asset.get('objection_to_address', '')}. "
        f"Creative direction: {asset.get('visual_direction', '')}. "
        f"CTA context: {asset.get('cta', profile['cta'])}. "
        f"Keep it visually concrete and platform-native."
    )


def build_visual_generation_plan(
    scaled_assets: list[dict[str, Any]],
    profile: dict[str, str],
    settings: dict[str, str],
) -> dict[str, Any]:
    if not env_flag(settings["visual_generation_enabled"]):
        return {
            "enabled": False,
            "batch_size": 0,
            "batches": [],
            "summary": {
                "total_visual_jobs": 0,
                "image_jobs": 0,
                "video_jobs": 0,
            },
        }

    batch_size = max(1, int(settings["visual_batch_size"]))
    jobs = []
    image_jobs = 0
    video_jobs = 0
    for asset in scaled_assets:
        asset_type = visual_asset_type(asset)
        if asset_type == "video":
            video_jobs += 1
            variant_count = int(settings["visual_video_variants"])
        else:
            image_jobs += 1
            variant_count = int(settings["visual_image_variants"])
        jobs.append(
            {
                "asset_id": asset["asset_id"],
                "source_asset_id": asset.get("source_asset_id", asset["asset_id"]),
                "platform": asset["platform"],
                "publish_window": asset["publish_window"],
                "theme": asset.get("theme", ""),
                "asset_type": asset_type,
                "variant_count": variant_count,
                "prompt": build_visual_prompt(asset, profile),
                "creative_direction": asset.get("visual_direction", ""),
                "output_filename": f"{slugify(asset['asset_id'])}{visual_file_extension(asset_type)}",
            }
        )

    batches = []
    for index in range(0, len(jobs), batch_size):
        batch_jobs = jobs[index : index + batch_size]
        batch_number = len(batches) + 1
        batches.append(
            {
                "batch_id": f"visual-batch-{batch_number:03d}",
                "sequence": batch_number,
                "job_count": len(batch_jobs),
                "job_types": sorted({job["asset_type"] for job in batch_jobs}),
                "jobs": batch_jobs,
            }
        )

    return {
        "enabled": True,
        "batch_size": batch_size,
        "batches": batches,
        "summary": {
            "total_visual_jobs": len(jobs),
            "image_jobs": image_jobs,
            "video_jobs": video_jobs,
        },
    }


def campaign_profile_from_active_campaign(active_campaign: dict[str, Any] | None) -> dict[str, str]:
    if not active_campaign:
        return derive_campaign_profile("AI-powered offer for lead generation and customer conversion.")
    brief = campaign_brief_text(active_campaign)
    if not brief:
        brief = "AI-powered offer for lead generation and customer conversion."
    return derive_campaign_profile(
        brief,
        product_name=campaign_product_name(active_campaign) or None,
        product_description=campaign_product_description(active_campaign) or None,
    )


def content_asset_blueprints(profile: dict[str, str]) -> list[dict[str, str]]:
    product = profile["product_display"]
    audience = profile["audience"]
    category = profile["category"]
    if category == "music-instrument":
        return [
            {
                "asset_id": "linkedin-authority-post",
                "platform": "LinkedIn",
                "content_type": "authority post",
                "title": f"Why {product} should be sold on tone, response, and confidence",
                "distribution_location": "LinkedIn company page",
                "goal": "Brand authority and trust",
            },
            {
                "asset_id": "x-thread-speed-to-lead",
                "platform": "X",
                "content_type": "thread",
                "title": f"{product}: the angles that make players pay attention",
                "distribution_location": "x.com brand account",
                "goal": "Reach and product curiosity",
            },
            {
                "asset_id": "facebook-conversion-post",
                "platform": "Facebook",
                "content_type": "feed post",
                "title": f"Facebook feature post for {product}",
                "distribution_location": "Facebook business page",
                "goal": "Family and community engagement",
            },
            {
                "asset_id": "email-newsletter-offer",
                "platform": "Email",
                "content_type": "newsletter",
                "title": f"Email feature spotlight for {product}",
                "distribution_location": "Email newsletter list",
                "goal": "Nurture inquiries and demo requests",
            },
            {
                "asset_id": "blog-outline-evergreen",
                "platform": "Website Blog",
                "content_type": "blog outline",
                "title": f"How to choose and position {product}",
                "distribution_location": "Website blog",
                "goal": "SEO and buying confidence",
            },
            {
                "asset_id": "short-video-script",
                "platform": "YouTube Shorts / Reels",
                "content_type": "short video script",
                "title": f"{product} demo hook",
                "distribution_location": "Short-form video channels",
                "goal": "Demo interest and awareness",
            },
            {
                "asset_id": "community-discussion-post",
                "platform": "Reddit / Community",
                "content_type": "discussion post",
                "title": f"{product} discussion starter for players and teachers",
                "distribution_location": "Relevant community forums",
                "goal": "Feedback and community discovery",
            },
        ]
    if category == "custom-fabrication":
        return [
            {
                "asset_id": "linkedin-authority-post",
                "platform": "LinkedIn",
                "content_type": "authority post",
                "title": f"Where {product} solves exact-fit tool problems faster",
                "distribution_location": "LinkedIn company page",
                "goal": "Trust and quote intent",
            },
            {
                "asset_id": "x-thread-speed-to-lead",
                "platform": "X",
                "content_type": "thread",
                "title": f"The exact-fit parts thread for {audience}",
                "distribution_location": "x.com brand account",
                "goal": "Reach and problem awareness",
            },
            {
                "asset_id": "facebook-conversion-post",
                "platform": "Facebook",
                "content_type": "feed post",
                "title": f"Facebook proof post for {product}",
                "distribution_location": "Facebook business page",
                "goal": "Social proof and quote requests",
            },
            {
                "asset_id": "email-newsletter-offer",
                "platform": "Email",
                "content_type": "newsletter",
                "title": f"Email offer for {product}",
                "distribution_location": "Email newsletter list",
                "goal": "Quote and fit-check replies",
            },
            {
                "asset_id": "blog-outline-evergreen",
                "platform": "Website Blog",
                "content_type": "blog outline",
                "title": f"How to use {product} for tool fit problems",
                "distribution_location": "Website blog",
                "goal": "SEO and buying confidence",
            },
            {
                "asset_id": "short-video-script",
                "platform": "YouTube Shorts / Reels",
                "content_type": "short video script",
                "title": f"{product} fit-check demo hook",
                "distribution_location": "Short-form video channels",
                "goal": "Visual proof and awareness",
            },
            {
                "asset_id": "community-discussion-post",
                "platform": "Reddit / Community",
                "content_type": "discussion post",
                "title": f"Tool part fit discussion for {audience}",
                "distribution_location": "Relevant community forums",
                "goal": "Objection discovery and use-case research",
            },
        ]
    if category == "retail-lifestyle":
        return [
            {
                "asset_id": "linkedin-authority-post",
                "platform": "LinkedIn",
                "content_type": "brand story post",
                "title": f"Why retailers like {product} win when they market the culture, not just the catalog",
                "distribution_location": "LinkedIn company page",
                "goal": "Brand story and retail credibility",
            },
            {
                "asset_id": "x-thread-speed-to-lead",
                "platform": "X",
                "content_type": "thread",
                "title": f"The next-drop thread for {product}",
                "distribution_location": "x.com brand account",
                "goal": "Drop awareness and product curiosity",
            },
            {
                "asset_id": "facebook-conversion-post",
                "platform": "Facebook",
                "content_type": "feed post",
                "title": f"Facebook post for the latest {product} outfit or gear combo",
                "distribution_location": "Facebook business page",
                "goal": "Store traffic and collection interest",
            },
            {
                "asset_id": "email-newsletter-offer",
                "platform": "Email",
                "content_type": "newsletter",
                "title": f"Email drop roundup for {product}",
                "distribution_location": "Email newsletter list",
                "goal": "Drive clicks into featured products and collections",
            },
            {
                "asset_id": "blog-outline-evergreen",
                "platform": "Website Blog",
                "content_type": "blog outline",
                "title": f"What to buy from {product} for streetwear, skate, and snow season",
                "distribution_location": "Website blog",
                "goal": "SEO and category buying intent",
            },
            {
                "asset_id": "short-video-script",
                "platform": "YouTube Shorts / Reels",
                "content_type": "short video script",
                "title": f"{product} haul or setup hook",
                "distribution_location": "Short-form video channels",
                "goal": "Visual product interest and shareability",
            },
            {
                "asset_id": "community-discussion-post",
                "platform": "Reddit / Community",
                "content_type": "discussion post",
                "title": f"{product} discussion starter for gear, fits, and current pickups",
                "distribution_location": "Relevant community forums",
                "goal": "Community feedback and product discovery",
            },
        ]
    return [
        {
            "asset_id": "linkedin-authority-post",
            "platform": "LinkedIn",
            "content_type": "authority post",
            "title": f"Why {product} is worth paying attention to for {audience}",
            "distribution_location": "LinkedIn company page",
            "goal": "Brand authority and product consideration",
        },
        {
            "asset_id": "x-thread-speed-to-lead",
            "platform": "X",
            "content_type": "thread",
            "title": f"The quick breakdown of why {product} matters",
            "distribution_location": "x.com brand account",
            "goal": "Reach and product curiosity",
        },
        {
            "asset_id": "facebook-conversion-post",
            "platform": "Facebook",
            "content_type": "feed post",
            "title": f"Facebook spotlight post for {product}",
            "distribution_location": "Facebook business page",
            "goal": "Interest and product discovery",
        },
        {
            "asset_id": "email-newsletter-offer",
            "platform": "Email",
            "content_type": "newsletter",
            "title": f"Email spotlight for {product}",
            "distribution_location": "Email newsletter list",
            "goal": "Drive interest and product clicks",
        },
        {
            "asset_id": "blog-outline-evergreen",
            "platform": "Website Blog",
            "content_type": "blog outline",
            "title": f"How to understand whether {product} is right for you",
            "distribution_location": "Website blog",
            "goal": "SEO and buying confidence",
        },
        {
            "asset_id": "short-video-script",
            "platform": "YouTube Shorts / Reels",
            "content_type": "short video script",
            "title": f"Short-form product hook for {product}",
            "distribution_location": "Short-form video channels",
            "goal": "Awareness and curiosity",
        },
        {
            "asset_id": "community-discussion-post",
            "platform": "Reddit / Community",
            "content_type": "discussion post",
            "title": f"Community discussion starter for people considering {product}",
            "distribution_location": "Relevant community forums",
            "goal": "Feedback and product discovery",
        },
    ]


def render_content_asset(blueprint: dict[str, str], profile: dict[str, str]) -> dict[str, Any]:
    product = profile["product_display"]
    audience = profile["audience"]
    pain_point = profile["pain_point"]
    mechanism = profile["mechanism"]
    desired_outcome = profile["desired_outcome"]
    value_proposition = profile["value_proposition"]
    cta = profile["cta"]
    hashtags = profile["hashtags"]
    platform = blueprint["platform"]
    category = profile["category"]

    if category == "music-instrument" and platform == "LinkedIn":
        final_copy = (
            f"{product} is easier to market when the story goes beyond specs.\n\n"
            f"Players, parents, and directors want three things fast: tone they can believe in, response that feels dependable, and an instrument that helps practice feel rewarding instead of frustrating.\n\n"
            f"That is the right lane for {product}: {mechanism}. The payoff is {desired_outcome}.\n\n"
            f"{cta}\n\n{hashtags}"
        )
    elif category == "music-instrument" and platform == "X":
        final_copy = "\n".join(
            [
                f"1/ A {product.lower()} is not just a list of specs.",
                "2/ Buyers listen for tone, response, and whether the instrument feels trustworthy in the hands.",
                f"3/ The strongest angle for {product} is {mechanism}.",
                "4/ That matters to students, parents, directors, and returning players alike.",
                f"5/ The real benefit is {desired_outcome}.",
                f"6/ {cta}",
            ]
        )
    elif category == "music-instrument" and platform == "Facebook":
        final_copy = (
            f"Shopping for a {product.lower()} is rarely just about price.\n\n"
            f"Parents want something a student will stick with. Teachers want response and tone they can trust. Players want an instrument that feels encouraging from the first rehearsal.\n\n"
            f"That is the case for {product}: {mechanism}. {cta}\n{hashtags}"
        )
    elif category == "music-instrument" and platform == "Email":
        final_copy = (
            f"Subject: A {product.lower()} that players will want to keep picking up\n\n"
            f"When an instrument feels more dependable, practice gets longer and frustration drops.\n\n"
            f"For {product}, the strongest message is not a dry spec sheet. It is the player outcome: {desired_outcome}. Lead with {mechanism}, then invite buyers to hear or try it for themselves.\n\n"
            f"{cta}"
        )
    elif category == "music-instrument" and platform == "Website Blog":
        final_copy = (
            f"Title: How to position {product} around tone, response, and confidence\n"
            f"- Section 1: What students, parents, and directors actually listen for\n"
            f"- Section 2: Why price-only messaging weakens trust\n"
            f"- Section 3: How {product} can be framed through {mechanism}\n"
            f"- Section 4: The emotional benefit: {desired_outcome}\n"
            f"- Section 5: Demo, pricing, and next-step CTA\nCTA: {cta}"
        )
    elif category == "music-instrument" and platform == "YouTube Shorts / Reels":
        final_copy = (
            f"Hook: If a {product.lower()} feels stiff or thin, practice gets frustrating fast.\n"
            "Problem: Buyers are really searching for confidence, tone, and dependable response.\n"
            f"Solution: Position {product} around {mechanism}.\n"
            "Visual: close-ups of keywork, embouchure, rehearsal, and a short demo phrase.\n"
            f"Close: {cta}"
        )
    elif category == "music-instrument":
        final_copy = (
            f"When you evaluate a {product.lower()} first, what matters most: tone, response, intonation, or comfort?\n\n"
            f"We are shaping the message for {product} around {mechanism} because buyers usually respond to how an instrument feels to play, not just a spec list.\n\n"
            f"What makes a {product.lower()} feel worth recommending?"
        )
    elif category == "custom-fabrication" and platform == "LinkedIn":
        final_copy = (
            f"Most tool part problems are not dramatic. They are expensive because they slow the work down.\n\n"
            f"When an off-the-shelf part does not fit an older, modified, or niche tool, teams burn time improvising. {product} is strongest when it is framed around {mechanism}.\n\n"
            f"The payoff is {desired_outcome}. Lead with the fit problem, show the part use case, and make the next step simple. {cta}\n\n"
            f"{hashtags}"
        )
    elif category == "custom-fabrication" and platform == "X":
        final_copy = "\n".join(
            [
                "1/ A lot of tool downtime comes from one small issue: the replacement part does not quite fit.",
                f"2/ {product} is strongest when the message focuses on {mechanism}.",
                "3/ That matters for discontinued tools, odd adapters, and rapid prototype fixes.",
                f"4/ The real outcome is {desired_outcome}.",
                "5/ Show the fit problem, the installed result, and the turnaround path.",
                f"6/ {cta}",
            ]
        )
    elif category == "custom-fabrication" and platform == "Facebook":
        final_copy = (
            f"When a tool part fails, the real cost is usually the delay that follows.\n\n"
            f"{product} helps {audience} solve that with {mechanism}. Instead of forcing a generic replacement to work, the message should show the exact-fit use case, the part outcome, and the easiest way to get a quote.\n\n"
            f"{cta}\n{hashtags}"
        )
    elif category == "custom-fabrication" and platform == "Email":
        final_copy = (
            f"Subject: Stop losing time on parts that almost fit\n\n"
            f"If a tool is older, modified, or niche, the replacement problem is usually not availability alone. It is fit. {product} works best when it is explained through {mechanism}.\n\n"
            f"Show the tool problem, the exact-fit part path, and the faster route to a working solution. {cta}"
        )
    elif category == "custom-fabrication" and platform == "Website Blog":
        final_copy = (
            f"Title: How {product} solves exact-fit problems for tools\n"
            f"- Section 1: Why off-the-shelf replacement parts fail on older or modified tools\n"
            f"- Section 2: Where custom-fit parts, adapters, and short-run prototypes make sense\n"
            f"- Section 3: How to evaluate fit, material choice, and turnaround tradeoffs\n"
            f"- Section 4: What {desired_outcome} looks like in repair and prototype workflows\n"
            f"- Section 5: Quote, fit check, and next-step CTA\nCTA: {cta}"
        )
    elif category == "custom-fabrication" and platform == "YouTube Shorts / Reels":
        final_copy = (
            "Hook: This tool is down because one part almost fits.\n"
            "Problem: Generic replacements waste time when the fit is off.\n"
            f"Solution: {product} is built around {mechanism}.\n"
            "Visual: show the bad fit, the custom part, and the installed result.\n"
            f"Close: {cta}"
        )
    elif category == "custom-fabrication":
        final_copy = (
            f"What is harder in your workflow right now: finding a replacement part that truly fits, or getting a prototype fast enough to test the fix?\n\n"
            f"We are shaping the message for {product} around {mechanism} because that is where the real buying decision usually happens.\n\n"
            f"What kind of tool part problem would you want solved first?"
        )
    elif category == "retail-lifestyle" and platform == "LinkedIn":
        final_copy = (
            f"Angle: Use {product} to show why culture-led retail beats generic catalog marketing.\n"
            f"- Focus on one concrete product mix or drop, not the whole store.\n"
            f"- Tie the post to {mechanism}.\n"
            f"- Show how that creates {desired_outcome}.\n"
            f"- End with: {cta}"
        )
    elif category == "retail-lifestyle" and platform == "X":
        final_copy = "\n".join(
            [
                f"1/ Start with one item, drop, or setup worth checking out at {product}.",
                "2/ Explain why it matters right now: fit, utility, style, or season.",
                "3/ Add one specific detail shoppers can picture immediately.",
                "4/ Keep the energy native to streetwear, skate, or snow culture.",
                f"5/ Show the payoff: {desired_outcome}.",
                f"6/ {cta}",
            ]
        )
    elif category == "retail-lifestyle" and platform == "Facebook":
        final_copy = (
            f"Lead with a specific pickup, fit, or setup from {product}.\n\n"
            f"Explain why the item matters for real shoppers instead of speaking in vague brand language. Use {mechanism} as the reason to care.\n\n"
            f"{cta}\n{hashtags}"
        )
    elif category == "retail-lifestyle" and platform == "Email":
        final_copy = (
            f"Subject: What is actually worth grabbing from {product} this week\n\n"
            f"Open with one featured drop, collection, or setup shoppers should care about.\n\n"
            f"Use product-specific details from the catalog or store experience, then close with {cta}"
        )
    elif category == "retail-lifestyle" and platform == "Website Blog":
        final_copy = (
            f"Title: What to actually shop from {product} right now\n"
            f"- Section 1: The shopper or season this post is for\n"
            f"- Section 2: The standout apparel, footwear, or hardgoods picks\n"
            f"- Section 3: Why those picks work together in a fit or setup\n"
            f"- Section 4: How {product} reduces buyer hesitation with selection, shipping, or returns\n"
            f"- Section 5: CTA and next step\nCTA: {cta}"
        )
    elif category == "retail-lifestyle" and platform == "YouTube Shorts / Reels":
        final_copy = (
            f"Hook: Here is the {product} pickup worth your attention.\n"
            "Problem: Most retail posts show a vibe but not the actual reason to buy.\n"
            f"Solution: Use {mechanism} and spotlight one real item or setup.\n"
            "Visual: close-up detail, full fit or board setup, then a quick reaction shot.\n"
            f"Close: {cta}"
        )
    elif category == "retail-lifestyle":
        final_copy = (
            f"What is the one item or setup you would actually want to see featured from {product} right now?\n\n"
            f"We are shaping the message around {mechanism}, but the post still needs a specific pickup people can picture.\n\n"
            "What product category should get the spotlight first?"
        )
    elif platform == "LinkedIn":
        final_copy = (
            f"{product} is easier to market when the message starts with a concrete buyer situation, not vague positioning.\n\n"
            f"For {audience}, the core challenge is that {pain_point}. {product} works best when it is framed through {mechanism}.\n\n"
            f"The reason to care is {desired_outcome}. Use the post to make the value easy to picture, then close with {cta}\n\n"
            f"{hashtags}"
        )
    elif platform == "X":
        final_copy = "\n".join(
            [
                f"1/ Most buyers do not need a giant explanation. They need a clear reason to care about {product}.",
                f"2/ For {audience}, the real friction is that {pain_point}.",
                f"3/ {product} stands out through {mechanism}.",
                f"4/ That creates {desired_outcome}.",
                "5/ Make the example specific enough that someone can picture using it.",
                f"6/ {cta}",
            ]
        )
    elif platform == "Facebook":
        final_copy = (
            f"If you are trying to decide whether {product} is actually worth checking out, start with the real use case.\n\n"
            f"For {audience}, {pain_point}. {product} addresses that with {mechanism}. "
            f"The result is {desired_outcome}.\n\n"
            f"{cta}\n{hashtags}"
        )
    elif platform == "Email":
        final_copy = (
            f"Subject: Why {product} is getting attention\n\n"
            f"For {audience}, {pain_point}. {product} is a stronger option when the message leads with {mechanism}.\n\n"
            f"The payoff is {desired_outcome}. If you want a closer look, {cta}\n\n"
            f"{cta}"
        )
    elif platform == "Website Blog":
        final_copy = (
            f"Title: Why {product} is relevant for {audience}\n"
            f"- Section 1: The hidden cost of {pain_point}\n"
            f"- Section 2: The buyer context where the product matters most\n"
            f"- Section 3: How {product} uses {mechanism}\n"
            f"- Section 4: What {desired_outcome} looks like in practice\n"
            f"- Section 5: CTA and next step\nCTA: {cta}"
        )
    elif platform == "YouTube Shorts / Reels":
        final_copy = (
            f"Hook: Here is why {product} is worth a second look.\n"
            f"Problem: {pain_point}.\n"
            f"Solution: {product} uses {mechanism}.\n"
            "Visual: show the problem first, then the product, then the outcome.\n"
            f"Close: {cta}"
        )
    else:
        final_copy = (
            f"What would make you take {product} seriously faster: a clearer use case, stronger proof, or a better explanation of the outcome?\n\n"
            f"For {audience}, the real issue is that {pain_point}. We are framing {product} around {mechanism} because that is the clearest reason to care.\n\n"
            "What would you need to see before you would actually consider buying it?"
        )

    return {
        **blueprint,
        "headline": blueprint["title"],
        "cta": cta,
        "hashtags": hashtags,
        "final_copy": final_copy,
    }


def copy_prompt_requirements(platform: str) -> list[str]:
    if platform == "LinkedIn":
        return [
            "Write 2-4 short paragraphs in a credible professional voice.",
            "Lead with a strong hook, then explain the product angle and end with the CTA.",
            "Keep the hashtags on the final line.",
        ]
    if platform == "X":
        return [
            "Write exactly 6 lines formatted as an X thread with 1/ through 6/ prefixes.",
            "Make each line concise and readable as a standalone post in the thread.",
            "Put the CTA on the final line.",
        ]
    if platform == "Facebook":
        return [
            "Write a conversational post for a broad audience.",
            "Use short paragraphs and make the benefit concrete.",
            "Keep the hashtags on the last line only.",
        ]
    if platform == "Email":
        return [
            "Start with a Subject line formatted as `Subject: ...`.",
            "Write 2-3 short paragraphs after the subject line.",
            "End with the CTA and do not include hashtags.",
        ]
    if platform == "Website Blog":
        return [
            "Return a blog outline, not a full article.",
            "Start with `Title:` and then list 5 sections.",
            "End with a CTA line.",
        ]
    if platform == "YouTube Shorts / Reels":
        return [
            "Return a short script with Hook, Problem, Solution, Visual, and Close labels.",
            "Keep each line compact and easy to record aloud.",
            "Make it feel native to short-form video.",
        ]
    return [
        "Write a discussion-style community post.",
        "Lead with a thoughtful question and invite replies.",
        "Avoid hashtags unless they feel natural to the platform.",
    ]


def build_copy_prompt(
    stage_id: str,
    asset: dict[str, Any],
    profile: dict[str, str],
    reference_copy: str,
) -> str:
    stage_goal = (
        "Create a strong draft that is ready for editorial review."
        if stage_id == "03-content-creation"
        else "Polish this into final publish-ready copy that feels native to the platform."
    )
    requirements = "\n".join(f"- {item}" for item in copy_prompt_requirements(asset["platform"]))
    editorial_notes = asset.get("editorial_notes", "")
    proof_points = asset.get("proof_points", [])
    if isinstance(proof_points, list):
        proof_points_text = "; ".join(str(item) for item in proof_points)
    else:
        proof_points_text = str(proof_points or "none")
    objection_text = str(asset.get("objection_to_address", "none"))
    pillar_text = str(asset.get("message_pillar", "none"))
    stage_text = str(asset.get("buyer_journey_stage", "not specified"))
    visual_direction = str(asset.get("visual_direction", "not specified"))
    product_description = str(profile.get("product_description", "") or "not provided")
    reference_label = (
        "Raw strategy notes to use for facts and direction only (rewrite from scratch):"
    )
    return "\n".join(
        [
            f"You are a senior digital marketing copywriter writing for {asset['platform']}.",
            "",
            "Campaign context:",
            f"- Product: {profile['product_display']}",
            f"- Brief: {profile['brief']}",
            f"- Product description and catalog detail: {product_description}",
            f"- Audience: {profile['audience']}",
            f"- Product category: {profile['category']}",
            f"- Primary pain/problem: {profile['pain_point']}",
            f"- Core mechanism/value angle: {profile['mechanism']}",
            f"- Desired outcome: {profile['desired_outcome']}",
            f"- Value proposition: {profile['value_proposition']}",
            f"- CTA to include: {profile['cta']}",
            f"- Hashtags to use when appropriate: {profile['hashtags']}",
            "",
            "Asset details:",
            f"- Platform: {asset['platform']}",
            f"- Content type: {asset['content_type']}",
            f"- Headline or angle: {asset['headline']}",
            f"- Distribution location: {asset['distribution_location']}",
            f"- Objective: {asset.get('objective', asset.get('goal', 'Platform engagement'))}",
            f"- Publish window: {asset.get('publish_window', 'Not scheduled yet')}",
            f"- Buyer journey stage: {stage_text}",
            f"- Message pillar: {pillar_text}",
            f"- Proof points to work with: {proof_points_text}",
            f"- Objection to address: {objection_text}",
            f"- Visual direction or creative note: {visual_direction}",
            f"- Stage goal: {stage_goal}",
            (
                f"- Editorial notes to respect: {editorial_notes}"
                if editorial_notes
                else "- Editorial notes to respect: none"
            ),
            "",
            reference_label,
            reference_copy,
            "",
            "Requirements:",
            requirements,
            "- Keep claims realistic and avoid unsupported guarantees.",
            "- Write this from scratch as one distinct asset, not as a generic template or lightly edited paraphrase.",
            "- Make the copy concrete: mention one real use case, product detail, buyer context, or outcome instead of generic marketing language.",
            "- Use details from the campaign description when they are relevant to the asset.",
            "- Avoid empty filler openings like 'Have you ever...' unless the brief genuinely calls for that style.",
            "- Do not default to lead-generation workflow language unless the brief is clearly about automation, booking, or follow-up systems.",
            "- Do not use placeholders like 'buyers', 'teams', or 'customers' when the brief gives a more specific audience or community.",
            "- Do not mention being an AI or add meta commentary.",
            "- Return only the finished copy text with no code fences or explanation.",
        ]
    )


def resolve_generate_endpoint(model_endpoint: str) -> str:
    if model_endpoint.rstrip("/").endswith("/api/generate"):
        return model_endpoint
    return f"{model_endpoint.rstrip('/')}/api/generate"


def call_local_model(prompt: str, settings: dict[str, str], timeout_seconds: float) -> str:
    payload = json.dumps(
        {
            "model": settings["copywriter_model_name"],
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": float(settings["copywriter_temperature"]),
            },
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        resolve_generate_endpoint(settings["model_endpoint"]),
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        payload = json.loads(response.read().decode("utf-8"))
    text = str(payload.get("response", "")).strip()
    if not text:
        raise ValueError("local model returned an empty copywriting response")
    return text


def generate_asset_copy(
    stage_id: str,
    asset: dict[str, Any],
    profile: dict[str, str],
    ai_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    reference_copy = asset.get("final_copy", "")
    generation = {
        "source": "template-fallback",
        "model_name": "",
        "queue_name": "",
        "fallback_reason": "",
    }
    if not ai_context:
        return {
            **asset,
            "copy_generation": generation,
        }

    settings = ai_context["settings"]
    if not env_flag(settings["copywriting_enabled"]):
        generation["fallback_reason"] = "copywriting disabled by configuration"
        return {
            **asset,
            "copy_generation": generation,
        }

    prompt = build_copy_prompt(stage_id, asset, profile, reference_copy)
    queue_root: Path = ai_context["queue_root"]
    output_dir = ai_context["output_dir"]
    timeout_seconds = float(settings["copywriter_timeout_seconds"])
    try:
        with claim_queue_slot(
            queue_root=queue_root,
            queue_name=settings["copywriter_queue_name"],
            max_concurrency=int(settings["copywriter_queue_max_concurrency"]),
            payload={
                "actor": f"{stage_id}-{asset['asset_id']}-copywriter",
                "stage_id": stage_id,
                "role": "copywriter",
                "model_name": settings["copywriter_model_name"],
            },
            poll_seconds=float(settings["queue_poll_seconds"]),
            timeout_seconds=float(settings["queue_timeout_seconds"]),
        ) as copywriter_queue:
            generated_text = call_local_model(prompt, settings, timeout_seconds)
            append_process_log(
                output_dir,
                "agent-runtime",
                "copy_generated",
                (
                    f"{stage_id}:{asset['asset_id']} via {settings['copywriter_model_name']} "
                    f"queue={copywriter_queue['queue_name']}"
                ),
            )
            generation = {
                "source": "local-model",
                "model_name": settings["copywriter_model_name"],
                "queue_name": copywriter_queue["queue_name"],
                "fallback_reason": "",
            }
            return {
                **asset,
                "final_copy": generated_text,
                "copy_generation": generation,
            }
    except (
        TimeoutError,
        urllib.error.URLError,
        urllib.error.HTTPError,
        json.JSONDecodeError,
        OSError,
        ValueError,
    ) as error:
        append_process_log(
            output_dir,
            "agent-runtime",
            "copy_generation_fallback",
            f"{stage_id}:{asset['asset_id']} -> {error}",
        )
        generation["fallback_reason"] = str(error)
        return {
            **asset,
            "copy_generation": generation,
        }


def experiment_definitions() -> list[dict[str, Any]]:
    return [
        {
            "experiment_id": "01-hook-angle-test",
            "name": "Hook angle test",
            "hypothesis": "Pain-led hooks and workflow-led hooks will perform differently by platform.",
            "variants": [
                {
                    "variant_id": "pain-point-led",
                    "label": "Pain-point led",
                    "focus": "pain",
                },
                {
                    "variant_id": "workflow-efficiency-led",
                    "label": "Workflow-efficiency led",
                    "focus": "workflow",
                },
            ],
        },
        {
            "experiment_id": "02-cta-wording-test",
            "name": "CTA wording test",
            "hypothesis": "A direct demo ask and a softer conversation ask will attract different buyer intent.",
            "variants": [
                {
                    "variant_id": "direct-demo-ask",
                    "label": "Direct demo ask",
                    "focus": "demo",
                },
                {
                    "variant_id": "conversation-ask",
                    "label": "Conversation ask",
                    "focus": "conversation",
                },
            ],
        },
        {
            "experiment_id": "03-message-frame-test",
            "name": "Message frame test",
            "hypothesis": "Authority framing and community framing will change engagement quality across channels.",
            "variants": [
                {
                    "variant_id": "authority-led",
                    "label": "Authority led",
                    "focus": "authority",
                },
                {
                    "variant_id": "community-led",
                    "label": "Community led",
                    "focus": "community",
                },
            ],
        },
    ]


def variant_cta(profile: dict[str, str], variant_id: str) -> str:
    if variant_id == "direct-demo-ask":
        return f"Reply DEMO to get the {profile['product']} walkthrough."
    if variant_id == "conversation-ask":
        return f"Reply and tell us where follow-up breaks down for your team."
    return profile["cta"]


def render_variant_copy(
    asset: dict[str, Any], profile: dict[str, str], experiment_id: str, variant_id: str
) -> str:
    product = profile["product_display"]
    audience = profile["audience"]
    pain_point = profile["pain_point"]
    mechanism = profile["mechanism"]
    desired_outcome = profile["desired_outcome"]
    hashtags = profile["hashtags"]
    platform = asset["platform"]
    cta = variant_cta(profile, variant_id)
    category = profile["category"]

    if experiment_id == "01-hook-angle-test":
        if category == "music-instrument":
            if variant_id == "pain-point-led":
                opener = "The fastest way to lose interest in an instrument is to make practice feel frustrating."
            else:
                opener = "The strongest instrument marketing usually starts with how it feels to play, not how it looks on a spec sheet."
        elif variant_id == "pain-point-led":
            opener = f"The expensive part of weak conversion is usually {pain_point}."
        else:
            opener = f"The growth bottleneck is usually a messy follow-up workflow, not lead volume."

        if platform == "X":
            return "\n".join(
                [
                    f"1/ {opener}",
                    f"2/ {product} uses {mechanism}.",
                    f"3/ That creates {desired_outcome}.",
                    f"4/ {cta}",
                ]
            )
        return (
            f"{opener}\n\n"
            f"{product} helps {audience} fix it with {mechanism}. "
            f"That creates {desired_outcome}.\n\n"
            f"{cta}\n{hashtags}"
        )

    if experiment_id == "02-cta-wording-test":
        if platform == "Email":
            return (
                f"Subject: {'Hear the difference in this offer' if category == 'music-instrument' else 'Improve follow-up without dropping leads'}\n\n"
                f"{product} helps {audience} solve {pain_point} with {mechanism}.\n\n"
                f"{cta}"
            )
        return (
            f"{product} helps {audience} solve {pain_point} with {mechanism}. "
            f"That means {desired_outcome}.\n\n"
            f"{cta}\n{hashtags}"
        )

    if variant_id == "authority-led":
        if category == "music-instrument":
            return (
                "The products that earn referrals are usually the ones that feel dependable before buyers can even explain why.\n\n"
                f"{product} is being framed around {mechanism}. That creates {desired_outcome}.\n\n"
                f"{cta}\n{hashtags}"
            )
        return (
            f"Teams that tighten response systems outperform teams that just buy more traffic.\n\n"
            f"{product} is built to solve {pain_point} with {mechanism}. "
            f"It gives operators a cleaner conversion path from first inquiry to booked conversation.\n\n"
            f"{cta}\n{hashtags}"
        )

    if category == "music-instrument":
        return (
            f"When you recommend a {product.lower()}, what matters more first: tone, response, comfort, or long-term durability?\n\n"
            f"We are testing how {product} can be framed through {mechanism}. We want to hear what actually makes an instrument feel worth recommending.\n\n"
            f"{cta}"
        )

    return (
        f"What is the real bottleneck after a lead comes in for {audience}: response speed, qualification, or handoff?\n\n"
        f"We are testing how {product} can reduce {pain_point} with {mechanism}. "
        f"We want to know which part of the pipeline hurts most in real teams.\n\n"
        f"{cta}"
    )


def build_experiment_packages(
    published_assets: list[dict[str, Any]], profile: dict[str, str]
) -> list[dict[str, Any]]:
    packages = []
    for experiment in experiment_definitions():
        variants = []
        for variant in experiment["variants"]:
            variant_assets = []
            for asset in published_assets:
                variant_assets.append(
                    {
                        "asset_id": asset["asset_id"],
                        "platform": asset["platform"],
                        "headline": asset["headline"],
                        "distribution_location": asset["distribution_location"],
                        "publish_window": asset["publish_window"],
                        "source_asset_id": asset["asset_id"],
                        "variant_copy": render_variant_copy(
                            asset,
                            profile,
                            experiment["experiment_id"],
                            variant["variant_id"],
                        ),
                    }
                )
            variants.append(
                {
                    **variant,
                    "assets": variant_assets,
                }
            )
        packages.append(
            {
                "experiment_id": experiment["experiment_id"],
                "name": experiment["name"],
                "hypothesis": experiment["hypothesis"],
                "variants": variants,
            }
        )
    return packages


def collect_campaign_files(base_dir: Path) -> list[Path]:
    files: list[Path] = []
    targets = [
        base_dir / "intake",
        base_dir / "reports",
        base_dir / "handoffs",
        base_dir / "approvals",
        base_dir / "outbound" / "social",
        base_dir / "outbound" / "approvals",
        base_dir / "outbound" / "experiments",
    ]
    for target in targets:
        if not target.exists():
            continue
        for path in sorted(target.rglob("*")):
            if path.is_file() and path.name != ".gitkeep":
                files.append(path)
    return files


def write_directory_zip(source_dir: Path, zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source_dir.rglob("*")):
            if path.is_file():
                archive.write(path, arcname=path.relative_to(source_dir))


def create_media_package(base_dir: Path, active_campaign: dict[str, Any] | None) -> dict[str, Any] | None:
    campaign_slug = campaign_file_slug(active_campaign)
    source_root = base_dir / "outbound" / "visual-content" / "generated" / campaign_slug
    if not source_root.exists():
        return None

    media_files = [path for path in sorted(source_root.rglob("*")) if path.is_file()]
    if not media_files:
        return None

    media_packages_dir = base_dir / "outbound" / "media-packages"
    media_packages_dir.mkdir(parents=True, exist_ok=True)
    media_dir = media_packages_dir / f"{campaign_slug}-media"
    if media_dir.exists():
        shutil.rmtree(media_dir)
    media_dir.mkdir(parents=True, exist_ok=True)

    copied_files: list[str] = []
    for path in media_files:
        relative = path.relative_to(source_root)
        destination = media_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        copied_files.append(str(destination))

    zip_path = media_packages_dir / f"{campaign_slug}-media.zip"
    write_directory_zip(media_dir, zip_path)
    return {
        "directory": str(media_dir),
        "zip_path": str(zip_path),
        "file_count": len(copied_files),
        "files": copied_files,
    }


def write_platform_content_files(bundle_dir: Path, base_dir: Path) -> None:
    stage6_handoff = base_dir / "handoffs" / "06-publishing-distribution-handoff.json"
    if stage6_handoff.exists():
        published_assets = load_json(str(stage6_handoff)).get("artifacts", {}).get(
            "published_asset_bundle", []
        )
        base_platform_dir = bundle_dir / "platform-content" / "base"
        base_platform_dir.mkdir(parents=True, exist_ok=True)
        for asset in published_assets:
            path = base_platform_dir / (
                f"{slugify(asset['platform'])}-{slugify(asset['asset_id'])}.txt"
            )
            path.write_text(
                "\n".join(
                    [
                        f"Platform: {asset['platform']}",
                        f"Headline: {asset['headline']}",
                        f"Location: {asset['distribution_location']}",
                        f"Publish window: {asset['publish_window']}",
                        "",
                        asset["final_copy"],
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

    stage8_handoff = base_dir / "handoffs" / "08-analytics-iteration-handoff.json"
    if stage8_handoff.exists():
        experiments = load_json(str(stage8_handoff)).get("artifacts", {}).get(
            "experiment_packages", []
        )
        experiment_dir = bundle_dir / "platform-content" / "experiments"
        experiment_dir.mkdir(parents=True, exist_ok=True)
        for experiment in experiments:
            for variant in experiment.get("variants", []):
                variant_dir = experiment_dir / slugify(experiment["experiment_id"]) / slugify(
                    variant["variant_id"]
                )
                variant_dir.mkdir(parents=True, exist_ok=True)
                for asset in variant.get("assets", []):
                    path = variant_dir / (
                        f"{slugify(asset['platform'])}-{slugify(asset['asset_id'])}.txt"
                    )
                    path.write_text(
                        "\n".join(
                            [
                                f"Experiment: {experiment['name']}",
                                f"Variant: {variant['label']}",
                                f"Platform: {asset['platform']}",
                                f"Headline: {asset['headline']}",
                                f"Location: {asset['distribution_location']}",
                                f"Publish window: {asset['publish_window']}",
                                "",
                                asset["variant_copy"],
                            ]
                        )
                        + "\n",
                        encoding="utf-8",
                    )

    stage9_handoff = base_dir / "handoffs" / "09-content-scaling-handoff.json"
    if not stage9_handoff.exists():
        return

    scaled_assets = load_json(str(stage9_handoff)).get("artifacts", {}).get(
        "scaled_asset_bundle", []
    )
    scaled_dir = bundle_dir / "platform-content" / "scaled"
    scaled_dir.mkdir(parents=True, exist_ok=True)
    for asset in scaled_assets:
        day_dir = scaled_dir / slugify(asset.get("publish_window", "day"))
        day_dir.mkdir(parents=True, exist_ok=True)
        path = day_dir / f"{slugify(asset['platform'])}-{slugify(asset['asset_id'])}.txt"
        path.write_text(
            "\n".join(
                [
                    f"Platform: {asset['platform']}",
                    f"Headline: {asset['headline']}",
                    f"Location: {asset['distribution_location']}",
                    f"Publish window: {asset['publish_window']}",
                    f"Theme: {asset.get('theme', '')}",
                    f"Message pillar: {asset.get('message_pillar', '')}",
                    f"Proof point: {'; '.join(asset.get('proof_points', []))}",
                    f"Objection: {asset.get('objection_to_address', '')}",
                    "",
                    asset["final_copy"],
                ]
            )
            + "\n",
            encoding="utf-8",
        )

    stage9_payload = load_json(str(stage9_handoff))
    visual_plan = stage9_payload.get("artifacts", {}).get("visual_generation_plan", {})
    if visual_plan.get("batches"):
        visual_batch_dir = bundle_dir / "visual-content" / "batches"
        visual_batch_dir.mkdir(parents=True, exist_ok=True)
        write_json(visual_batch_dir / "visual-generation-summary.json", visual_plan)
        for batch in visual_plan.get("batches", []):
            write_json(visual_batch_dir / f"{batch['batch_id']}.json", batch)

    generated_visual_root = (
        base_dir
        / "outbound"
        / "visual-content"
        / "generated"
        / campaign_file_slug(stage9_payload.get("active_campaign"))
    )
    if generated_visual_root.exists():
        generated_bundle_root = bundle_dir / "media"
        for path in sorted(generated_visual_root.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(generated_visual_root)
            destination = generated_bundle_root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)


def write_experiment_outputs(
    output_dir: str,
    active_campaign: dict[str, Any] | None,
    experiment_packages: list[dict[str, Any]],
) -> dict[str, Any]:
    base_dir = Path(output_dir)
    experiments_dir = base_dir / "outbound" / "experiments"
    experiments_dir.mkdir(parents=True, exist_ok=True)
    brief_slug = campaign_file_slug(active_campaign)
    written_files = []
    for experiment in experiment_packages:
        path = experiments_dir / f"{brief_slug}-{experiment['experiment_id']}.json"
        payload = {
            "generated_at": utc_now(),
            "campaign_brief": campaign_brief_text(active_campaign),
            **experiment,
        }
        write_json(path, payload)
        written_files.append(str(path))
    return {
        "directory": str(experiments_dir),
        "files": written_files,
    }


def write_visual_batch_outputs(
    output_dir: str,
    active_campaign: dict[str, Any] | None,
    visual_generation_plan: dict[str, Any],
) -> dict[str, Any]:
    base_dir = Path(output_dir)
    visual_batches_dir = base_dir / "outbound" / "visual-batches"
    visual_batches_dir.mkdir(parents=True, exist_ok=True)
    brief_slug = campaign_file_slug(active_campaign)
    batch_root = visual_batches_dir / brief_slug
    if batch_root.exists():
        shutil.rmtree(batch_root)
    batch_root.mkdir(parents=True, exist_ok=True)

    written_files = []
    for batch in visual_generation_plan.get("batches", []):
        batch_path = batch_root / f"{batch['batch_id']}.json"
        write_json(batch_path, batch)
        written_files.append(str(batch_path))

    summary_path = batch_root / "visual-generation-summary.json"
    write_json(summary_path, visual_generation_plan)
    written_files.append(str(summary_path))
    return {
        "directory": str(batch_root),
        "files": written_files,
    }


def read_json_response(url: str, timeout_seconds: float, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    request_payload = None
    headers = {}
    method = "GET"
    if payload is not None:
        request_payload = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    request = urllib.request.Request(
        url,
        data=request_payload,
        headers=headers,
        method=method,
    )
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        return json.loads(response.read().decode("utf-8"))


def read_binary_response(url: str, timeout_seconds: float) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout_seconds) as response:
        return response.read()


def apply_template_placeholders(value: Any, placeholders: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {
            key: apply_template_placeholders(item, placeholders)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [apply_template_placeholders(item, placeholders) for item in value]
    if not isinstance(value, str):
        return value

    exact_match = re.fullmatch(r"\{\{([A-Z0-9_]+)\}\}", value.strip())
    if exact_match:
        return placeholders.get(exact_match.group(1), value)

    rendered = value
    for key, replacement in placeholders.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", str(replacement))
    return rendered


def visual_job_placeholders(
    job: dict[str, Any],
    settings: dict[str, str],
    seed: int,
    filename_prefix: str,
) -> dict[str, Any]:
    return {
        "PROMPT": job["prompt"],
        "NEGATIVE_PROMPT": settings["visual_negative_prompt"],
        "FILENAME_PREFIX": filename_prefix,
        "SEED": seed,
        "STEPS": int(settings["visual_steps"]),
        "CFG": float(settings["visual_cfg"]),
        "SAMPLER_NAME": settings["visual_sampler_name"],
        "SCHEDULER": settings["visual_scheduler"],
        "WIDTH": int(settings["visual_width"]),
        "HEIGHT": int(settings["visual_height"]),
        "IMAGE_MODEL_NAME": settings.get("visual_image_model_name", ""),
        "IMAGE_CHECKPOINT_NAME": settings.get("visual_image_checkpoint_name", ""),
        "IMAGE_TEXT_ENCODER_NAME": settings.get("visual_image_text_encoder_name", ""),
        "IMAGE_VAE_NAME": settings.get("visual_image_vae_name", ""),
        "VIDEO_MODEL_NAME": settings.get("visual_video_model_name", ""),
        "VIDEO_DURATION_SECONDS": str(settings["visual_video_duration_seconds"]),
        "VIDEO_FRAME_RATE": resolve_visual_video_frame_rate(settings),
        "VIDEO_LENGTH_FRAMES": resolve_visual_video_length_frames(settings),
        "ASSET_ID": job["asset_id"],
        "ASSET_TYPE": job["asset_type"],
        "PLATFORM": job["platform"],
        "PUBLISH_WINDOW": job["publish_window"],
        "OUTPUT_FILENAME": job["output_filename"],
    }


def load_visual_workflow_template(
    template_path: str,
    placeholders: dict[str, Any],
) -> dict[str, Any]:
    workflow_template = load_json(template_path)
    rendered = apply_template_placeholders(workflow_template, placeholders)
    if not isinstance(rendered, dict):
        raise ValueError(f"visual workflow template must render to a JSON object: {template_path}")
    return rendered


def available_visual_checkpoints(settings: dict[str, str]) -> list[str]:
    endpoint = settings["visual_model_endpoint"].rstrip("/")
    payload = read_json_response(
        f"{endpoint}/object_info/CheckpointLoaderSimple",
        timeout_seconds=min(10.0, float(settings["visual_timeout_seconds"])),
    )
    checkpoint_options = (
        payload.get("CheckpointLoaderSimple", {})
        .get("input", {})
        .get("required", {})
        .get("ckpt_name", [])
    )
    if checkpoint_options and isinstance(checkpoint_options[0], list):
        return [str(option) for option in checkpoint_options[0] if str(option).strip()]
    return []


def resolve_visual_checkpoint_name(settings: dict[str, str]) -> str:
    configured_name = str(settings.get("visual_checkpoint_name", "")).strip()
    available = available_visual_checkpoints(settings)
    if not available:
        if configured_name:
            return configured_name
        raise ValueError("visual runtime did not report any available checkpoints")

    if configured_name in available:
        return configured_name

    preferred_fallbacks = [
        "dreamshaper_8.safetensors",
        "Realistic_Vision_V6.0_NV_B1_fp16.safetensors",
        "Realistic_Vision_V5.1_fp16-no-ema.safetensors",
        "AOM3A3.safetensors",
        "AOM2-Hard.safetensors",
        "counterfeitV30_v30.safetensors",
    ]
    for candidate in preferred_fallbacks:
        if candidate in available:
            return candidate

    return available[0]


def resolve_visual_image_model_name(settings: dict[str, str]) -> str:
    workflow_path = str(settings.get("visual_image_workflow_path", "")).strip()
    if workflow_path:
        return str(
            settings.get("visual_image_model_name")
            or settings.get("visual_image_checkpoint_name")
            or settings.get("visual_checkpoint_name", "")
        ).strip()

    configured_name = str(
        settings.get("visual_image_checkpoint_name")
        or settings.get("visual_image_model_name")
        or settings.get("visual_checkpoint_name", "")
    ).strip()

    checkpoint_settings = dict(settings)
    checkpoint_settings["visual_model_endpoint"] = settings.get(
        "visual_image_model_endpoint",
        settings["visual_model_endpoint"],
    )
    checkpoint_settings["visual_checkpoint_name"] = configured_name
    return resolve_visual_checkpoint_name(checkpoint_settings)


def workflow_template_name(template_path: str, default_name: str) -> str:
    candidate = Path(template_path).name.strip()
    if not candidate:
        return default_name
    if candidate.endswith(".json"):
        candidate = candidate[:-5]
    return slugify(candidate) or default_name


def resolve_visual_video_frame_rate(settings: dict[str, str]) -> int:
    configured_value = str(settings.get("visual_video_frame_rate", "25")).strip()
    try:
        frame_rate = int(configured_value)
    except ValueError:
        frame_rate = 25
    return max(1, frame_rate)


def resolve_visual_video_length_frames(settings: dict[str, str]) -> int:
    duration_value = str(settings.get("visual_video_duration_seconds", "6")).strip()
    try:
        duration_seconds = float(duration_value)
    except ValueError:
        duration_seconds = 6.0
    target_frame_count = max(1, int(round(duration_seconds * resolve_visual_video_frame_rate(settings))))
    if (target_frame_count - 1) % 8 == 0:
        return target_frame_count
    return target_frame_count + (8 - ((target_frame_count - 1) % 8))


def visual_job_settings(settings: dict[str, str], asset_type: str) -> dict[str, str]:
    job_settings = dict(settings)
    if asset_type == "video":
        job_settings["visual_runtime_type"] = settings.get(
            "visual_video_runtime_type",
            settings["visual_runtime_type"],
        )
        job_settings["visual_model_endpoint"] = settings.get(
            "visual_video_model_endpoint",
            settings["visual_model_endpoint"],
        )
        workflow_path = str(settings.get("visual_video_workflow_path", "")).strip()
        job_settings["visual_workflow_path"] = workflow_path
        job_settings["visual_model_name"] = settings.get("visual_video_model_name", "")
        job_settings["visual_workflow_name"] = workflow_template_name(
            workflow_path,
            "ltx-video-fallback",
        )
        job_settings["visual_generation_mode"] = (
            "ltx-native-video" if workflow_path else "ltx-image-to-video-fallback"
        )
        job_settings["visual_source_suffix"] = (
            "-ltx-native-source" if workflow_path else "-ltx-fallback-source"
        )
    else:
        job_settings["visual_runtime_type"] = settings.get(
            "visual_image_runtime_type",
            settings["visual_runtime_type"],
        )
        job_settings["visual_model_endpoint"] = settings.get(
            "visual_image_model_endpoint",
            settings["visual_model_endpoint"],
        )
        workflow_path = str(settings.get("visual_image_workflow_path", "")).strip()
        job_settings["visual_workflow_path"] = workflow_path
        resolved_image_model_name = resolve_visual_image_model_name(settings)
        job_settings["visual_model_name"] = resolved_image_model_name
        job_settings["visual_checkpoint_name"] = resolved_image_model_name
        job_settings["visual_image_model_name"] = resolved_image_model_name
        job_settings["visual_image_checkpoint_name"] = resolved_image_model_name
        job_settings["visual_workflow_name"] = workflow_template_name(
            workflow_path,
            "checkpoint-image-generation",
        )
        job_settings["visual_generation_mode"] = (
            "flux-image-workflow" if workflow_path else "checkpoint-image-generation"
        )
        job_settings["visual_source_suffix"] = "-flux-image-source"
    return job_settings


def visual_runtime_available(settings: dict[str, str]) -> bool:
    try:
        read_json_response(
            f"{settings['visual_model_endpoint'].rstrip('/')}/history",
            timeout_seconds=min(10.0, float(settings["visual_timeout_seconds"])),
        )
        return True
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        json.JSONDecodeError,
        OSError,
    ):
        return False


def visual_plan_runtime_available(
    settings: dict[str, str],
    visual_generation_plan: dict[str, Any],
) -> bool:
    asset_types = {
        str(job.get("asset_type", "image"))
        for batch in visual_generation_plan.get("batches", [])
        for job in batch.get("jobs", [])
    }
    if not asset_types:
        return visual_runtime_available(settings)
    return all(
        visual_runtime_available(visual_job_settings(settings, asset_type))
        for asset_type in asset_types
    )


def comfyui_prompt_graph(
    prompt_text: str,
    filename_prefix: str,
    settings: dict[str, str],
    seed: int,
) -> dict[str, Any]:
    return {
        "3": {
            "inputs": {
                "seed": seed,
                "steps": int(settings["visual_steps"]),
                "cfg": float(settings["visual_cfg"]),
                "sampler_name": settings["visual_sampler_name"],
                "scheduler": settings["visual_scheduler"],
                "denoise": 1,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
            "class_type": "KSampler",
        },
        "4": {
            "inputs": {
                "ckpt_name": settings["visual_checkpoint_name"],
            },
            "class_type": "CheckpointLoaderSimple",
        },
        "5": {
            "inputs": {
                "width": int(settings["visual_width"]),
                "height": int(settings["visual_height"]),
                "batch_size": 1,
            },
            "class_type": "EmptyLatentImage",
        },
        "6": {
            "inputs": {
                "text": prompt_text,
                "clip": ["4", 1],
            },
            "class_type": "CLIPTextEncode",
        },
        "7": {
            "inputs": {
                "text": settings["visual_negative_prompt"],
                "clip": ["4", 1],
            },
            "class_type": "CLIPTextEncode",
        },
        "8": {
            "inputs": {
                "samples": ["3", 0],
                "vae": ["4", 2],
            },
            "class_type": "VAEDecode",
        },
        "9": {
            "inputs": {
                "filename_prefix": filename_prefix,
                "images": ["8", 0],
            },
            "class_type": "SaveImage",
        },
    }


def extract_comfyui_output_refs(
    history_payload: dict[str, Any],
    output_keys: list[str],
) -> list[dict[str, Any]]:
    if "outputs" in history_payload:
        outputs = history_payload.get("outputs", {})
    else:
        outputs = {}
        for item in history_payload.values():
            if isinstance(item, dict) and "outputs" in item:
                outputs = item.get("outputs", {})
                break
    images: list[dict[str, Any]] = []
    for node_output in outputs.values():
        if not isinstance(node_output, dict):
            continue
        for output_key in output_keys:
            for image in node_output.get(output_key, []):
                if isinstance(image, dict):
                    images.append(image)
    return images


def extract_comfyui_images(history_payload: dict[str, Any]) -> list[dict[str, Any]]:
    return extract_comfyui_output_refs(history_payload, ["images"])


def extract_comfyui_videos(history_payload: dict[str, Any]) -> list[dict[str, Any]]:
    return extract_comfyui_output_refs(history_payload, ["videos", "gifs"])


def generate_visual_seed(job: dict[str, Any]) -> int:
    numeric = "".join(ch for ch in job["asset_id"] if ch.isdigit())
    if numeric:
        return int(numeric[-9:])
    return int(time.time()) % 1_000_000_000


def compress_generated_image(source_path: Path, destination_path: Path) -> None:
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(source_path),
            "-compression_level",
            "9",
            str(destination_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def render_generated_video(source_path: Path, destination_path: Path, duration_seconds: str) -> None:
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-i",
            str(source_path),
            "-t",
            str(duration_seconds),
            "-vf",
            "scale=1080:-2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "28",
            str(destination_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def normalize_generated_video(source_path: Path, destination_path: Path) -> None:
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    if source_path.resolve() == destination_path.resolve():
        return
    if source_path.suffix.lower() == destination_path.suffix.lower():
        shutil.copyfile(source_path, destination_path)
        return

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(source_path),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(destination_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def build_visual_job_prompt_graph(
    job: dict[str, Any],
    settings: dict[str, str],
    filename_prefix: str,
    seed: int,
) -> dict[str, Any]:
    workflow_path = str(settings.get("visual_workflow_path", "")).strip()
    if workflow_path:
        return load_visual_workflow_template(
            workflow_path,
            visual_job_placeholders(job, settings, seed, filename_prefix),
        )
    return comfyui_prompt_graph(
        prompt_text=job["prompt"],
        filename_prefix=filename_prefix,
        settings=settings,
        seed=seed,
    )


def download_comfyui_output_ref(
    endpoint: str,
    output_ref: dict[str, Any],
    timeout_seconds: float,
) -> bytes:
    query = urllib.parse.urlencode(
        {
            "filename": output_ref.get("filename", ""),
            "subfolder": output_ref.get("subfolder", ""),
            "type": output_ref.get("type", "output"),
        }
    )
    return read_binary_response(
        f"{endpoint}/view?{query}",
        timeout_seconds=timeout_seconds,
    )


def generate_visual_job(
    output_dir: str,
    campaign_slug: str,
    job: dict[str, Any],
    settings: dict[str, str],
) -> dict[str, Any]:
    if settings["visual_runtime_type"] != "comfyui":
        raise ValueError(f"unsupported visual runtime type: {settings['visual_runtime_type']}")

    timeout_seconds = float(settings["visual_timeout_seconds"])
    endpoint = settings["visual_model_endpoint"].rstrip("/")
    filename_prefix = (
        f"{campaign_slug}/{slugify(job['publish_window'])}/{slugify(job['asset_id'])}"
    )
    prompt_graph = build_visual_job_prompt_graph(
        job=job,
        settings=settings,
        filename_prefix=filename_prefix,
        seed=generate_visual_seed(job),
    )
    try:
        prompt_response = read_json_response(
            f"{endpoint}/prompt",
            timeout_seconds=timeout_seconds,
            payload={
                "client_id": f"visual-{job['asset_id']}",
                "prompt": prompt_graph,
            },
        )
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read().decode("utf-8", errors="replace").strip()
        except OSError:
            detail = ""
        if detail:
            raise ValueError(
                f"visual runtime rejected prompt for {job['asset_id']}: HTTP {error.code} {detail}"
            ) from error
        raise
    prompt_id = str(prompt_response.get("prompt_id", "")).strip()
    if not prompt_id:
        raise ValueError("visual runtime did not return a prompt_id")

    history_payload: dict[str, Any] = {}
    start_time = time.monotonic()
    while time.monotonic() - start_time <= timeout_seconds:
        history_payload = read_json_response(
            f"{endpoint}/history/{urllib.parse.quote(prompt_id)}",
            timeout_seconds=timeout_seconds,
        )
        generated_root = (
            Path(output_dir)
            / "outbound"
            / "visual-content"
            / "generated"
            / campaign_slug
            / slugify(job["publish_window"])
        )
        generated_root.mkdir(parents=True, exist_ok=True)
        output_path = generated_root / job["output_filename"]

        if job["asset_type"] == "video":
            videos = extract_comfyui_videos(history_payload)
            if videos:
                video_ref = videos[0]
                source_suffix = Path(str(video_ref.get("filename", ""))).suffix or ".mp4"
                source_video_path = generated_root / (
                    f"{slugify(job['asset_id'])}{settings['visual_source_suffix']}{source_suffix}"
                )
                source_video_path.write_bytes(
                    download_comfyui_output_ref(endpoint, video_ref, timeout_seconds)
                )
                normalize_generated_video(source_video_path, output_path)
                return {
                    "asset_id": job["asset_id"],
                    "asset_type": job["asset_type"],
                    "status": "generated",
                    "output_path": str(output_path),
                    "source_video_path": str(source_video_path),
                    "generation_mode": settings["visual_generation_mode"],
                    "workflow_name": settings.get("visual_workflow_name", ""),
                    "model_name": settings.get("visual_model_name", ""),
                    "publish_window": job["publish_window"],
                    "platform": job["platform"],
                }

        images = extract_comfyui_images(history_payload)
        if images:
            image_ref = images[0]
            image_bytes = download_comfyui_output_ref(endpoint, image_ref, timeout_seconds)
            original_image_path = generated_root / (
                f"{slugify(job['asset_id'])}{settings['visual_source_suffix']}.png"
            )
            original_image_path.write_bytes(image_bytes)
            if job["asset_type"] == "video":
                render_generated_video(
                    original_image_path,
                    output_path,
                    settings["visual_video_duration_seconds"],
                )
                return {
                    "asset_id": job["asset_id"],
                    "asset_type": job["asset_type"],
                    "status": "generated",
                    "output_path": str(output_path),
                    "source_image_path": str(original_image_path),
                    "generation_mode": settings["visual_generation_mode"],
                    "workflow_name": settings.get("visual_workflow_name", ""),
                    "model_name": settings.get("visual_model_name", ""),
                    "publish_window": job["publish_window"],
                    "platform": job["platform"],
                }
            else:
                compress_generated_image(original_image_path, output_path)
            return {
                "asset_id": job["asset_id"],
                "asset_type": job["asset_type"],
                "status": "generated",
                "output_path": str(output_path),
                "source_image_path": str(original_image_path),
                "generation_mode": settings["visual_generation_mode"],
                "workflow_name": settings.get("visual_workflow_name", ""),
                "model_name": settings.get("visual_model_name", ""),
                "publish_window": job["publish_window"],
                "platform": job["platform"],
            }
        time.sleep(2)

    raise TimeoutError(f"timed out waiting for visual output for {job['asset_id']}")


def process_visual_generation_plan(
    output_dir: str,
    active_campaign: dict[str, Any] | None,
    visual_generation_plan: dict[str, Any],
    settings: dict[str, str],
) -> dict[str, Any]:
    campaign_slug = campaign_file_slug(active_campaign)
    results_dir = (
        Path(output_dir)
        / "outbound"
        / "visual-content"
        / "results"
        / campaign_slug
    )
    if results_dir.exists():
        shutil.rmtree(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    runtime_profiles = {
        "image": {
            "workflow_name": workflow_template_name(
                str(settings.get("visual_image_workflow_path", "")).strip(),
                "checkpoint-image-generation",
            ),
            "workflow_path": str(settings.get("visual_image_workflow_path", "")).strip(),
            "model_name": resolve_visual_image_model_name(settings),
        },
        "video": {
            "workflow_name": workflow_template_name(
                str(settings.get("visual_video_workflow_path", "")).strip(),
                "ltx-video-fallback",
            ),
            "workflow_path": str(settings.get("visual_video_workflow_path", "")).strip(),
            "model_name": str(settings.get("visual_video_model_name", "")).strip(),
            "frame_rate": resolve_visual_video_frame_rate(settings),
            "duration_seconds": str(settings.get("visual_video_duration_seconds", "")).strip(),
            "length_frames": resolve_visual_video_length_frames(settings),
        },
    }

    if not visual_generation_plan.get("enabled"):
        summary = {
            "campaign_slug": campaign_slug,
            "enabled": False,
            "processed_batches": 0,
            "generated_assets": 0,
            "failed_assets": 0,
            "results_directory": str(results_dir),
            "runtime_profiles": runtime_profiles,
            "batch_results": [],
        }
        write_json(results_dir / "visual-generation-results.json", summary)
        return summary

    if not visual_plan_runtime_available(settings, visual_generation_plan):
        summary = {
            "campaign_slug": campaign_slug,
            "enabled": True,
            "processed_batches": 0,
            "generated_assets": 0,
            "failed_assets": 0,
            "results_directory": str(results_dir),
            "runtime_available": False,
            "runtime_profiles": runtime_profiles,
            "batch_results": [],
        }
        write_json(results_dir / "visual-generation-results.json", summary)
        return summary

    batch_results = []
    generated_assets = 0
    failed_assets = 0
    for batch in visual_generation_plan.get("batches", []):
        job_results = []
        for job in batch.get("jobs", []):
            try:
                result = generate_visual_job(
                    output_dir,
                    campaign_slug,
                    job,
                    visual_job_settings(settings, job["asset_type"]),
                )
                generated_assets += 1
                job_results.append(result)
            except (
                TimeoutError,
                urllib.error.URLError,
                urllib.error.HTTPError,
                json.JSONDecodeError,
                OSError,
                ValueError,
                subprocess.CalledProcessError,
            ) as error:
                failed_assets += 1
                job_results.append(
                    {
                        "asset_id": job["asset_id"],
                        "asset_type": job["asset_type"],
                        "status": "failed",
                        "error": str(error),
                        "publish_window": job["publish_window"],
                        "platform": job["platform"],
                    }
                )
        batch_result = {
            "batch_id": batch["batch_id"],
            "sequence": batch["sequence"],
            "job_count": batch["job_count"],
            "results": job_results,
        }
        batch_results.append(batch_result)
        write_json(results_dir / f"{batch['batch_id']}-results.json", batch_result)

    summary = {
        "campaign_slug": campaign_slug,
        "enabled": True,
        "processed_batches": len(batch_results),
        "generated_assets": generated_assets,
        "failed_assets": failed_assets,
        "results_directory": str(results_dir),
        "runtime_available": True,
        "runtime_profiles": runtime_profiles,
        "batch_results": batch_results,
    }
    write_json(results_dir / "visual-generation-results.json", summary)
    return summary


def create_campaign_bundle(
    output_dir: str,
    active_campaign: dict[str, Any] | None,
    experiment_output: dict[str, Any] | None,
) -> dict[str, Any]:
    base_dir = Path(output_dir)
    bundles_dir = base_dir / "outbound" / "campaign-bundles"
    bundles_dir.mkdir(parents=True, exist_ok=True)
    brief_slug = campaign_file_slug(active_campaign)
    bundle_dir = bundles_dir / f"{brief_slug}-bundle"
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    media_package = create_media_package(base_dir, active_campaign)

    manifest = {
        "generated_at": utc_now(),
        "campaign_brief": campaign_brief_text(active_campaign),
        "source": (active_campaign or {}).get("source", ""),
        "experiment_files": (experiment_output or {}).get("files", []),
    }
    if media_package:
        manifest["media_package"] = {
            "directory": media_package["directory"],
            "zip_path": media_package["zip_path"],
            "file_count": media_package["file_count"],
        }
    if not manifest["experiment_files"]:
        experiments_dir = base_dir / "outbound" / "experiments"
        manifest["experiment_files"] = [
            str(path)
            for path in sorted(experiments_dir.glob(f"{brief_slug}-*.json"))
            if path.is_file()
        ]
    write_json(bundle_dir / "bundle-manifest.json", manifest)

    for source in collect_campaign_files(base_dir):
        relative = source.relative_to(base_dir)
        destination = bundle_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    write_platform_content_files(bundle_dir, base_dir)

    zip_path = bundles_dir / f"{brief_slug}-bundle.zip"
    write_directory_zip(bundle_dir, zip_path)

    bundle = {
        "bundle_directory": str(bundle_dir),
        "zip_path": str(zip_path),
    }
    if media_package:
        bundle["media_package_directory"] = media_package["directory"]
        bundle["media_package_zip_path"] = media_package["zip_path"]
        bundle["media_file_count"] = media_package["file_count"]
    return bundle


def require_artifacts(
    stage_id: str, upstream_artifacts: dict[str, Any], required_keys: list[str]
) -> None:
    missing = [key for key in required_keys if not upstream_artifacts.get(key)]
    if missing:
        raise ValueError(
            f"stage {stage_id} missing required upstream artifacts: {', '.join(missing)}"
        )


def build_stage_artifacts(
    stage: dict[str, Any],
    active_campaign: dict[str, Any] | None,
    upstream_handoff: dict[str, Any] | None,
    ai_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    profile = campaign_profile_from_active_campaign(active_campaign)
    research_pack = campaign_research_pack(profile)
    stage_id = stage["id"]
    upstream_artifacts = upstream_handoff.get("artifacts", {}) if upstream_handoff else {}

    if stage_id == "01-strategy-research":
        return {
            "campaign_profile": profile,
            "audience_profile": {
                "primary_audience": profile["audience"],
                "core_problem": profile["pain_point"],
                "buying_trigger": profile["buying_trigger"],
            },
            "persona_pack": research_pack["persona_pack"],
            "positioning": {
                "offer": profile["product_display"],
                "value_proposition": profile["value_proposition"],
                "cta": profile["cta"],
            },
            "keyword_strategy": {
                "core_terms": profile["keyword_focus"],
                "supporting_terms": profile["supporting_keywords"],
            },
            "competitor_gap_report": research_pack["competitor_gap_report"],
            "content_pillars": research_pack["content_pillars"],
            "proof_points": research_pack["proof_points"],
            "objections": research_pack["objections"],
            "channel_strategy": [
                {"platform": blueprint["platform"], "reason": blueprint["goal"]}
                for blueprint in content_asset_blueprints(profile)
            ],
        }

    if stage_id == "02-ideation-planning":
        require_artifacts(
            stage_id,
            upstream_artifacts,
            ["audience_profile", "positioning", "keyword_strategy", "content_pillars", "proof_points", "objections"],
        )
        blueprints = content_asset_blueprints(profile)
        return {
            "content_program": {
                "theme": f"{profile['product_display']}: {profile['content_angle']}",
                "campaign_goal": "Generate platform-specific demand and move prospects to a conversation.",
                "distribution_mix": [item["platform"] for item in blueprints],
                "core_offer": profile["value_proposition"],
                "primary_use_case": research_pack["proof_points"][0],
                "main_objection_to_overcome": research_pack["objections"][0],
            },
            "editorial_calendar": [
                {
                    "asset_id": blueprint["asset_id"],
                    "platform": blueprint["platform"],
                    "publish_window": f"Day {index + 1}",
                    "goal": blueprint["goal"],
                    "buyer_journey_stage": asset_stage_for_platform(blueprint["platform"]),
                    "message_pillar": asset_message_pillar(blueprint, research_pack, index),
                    "proof_point": asset_proof_point(blueprint, research_pack, index),
                    "primary_hook": asset_primary_hook(
                        profile,
                        blueprint,
                        asset_proof_point(blueprint, research_pack, index),
                    ),
                }
                for index, blueprint in enumerate(blueprints)
            ],
            "content_briefs": [
                {
                    **blueprint,
                    "target_audience": profile["audience"],
                    "problem_to_address": profile["pain_point"],
                    "mechanism_to_highlight": profile["mechanism"],
                    "cta": profile["cta"],
                    "buyer_journey_stage": asset_stage_for_platform(blueprint["platform"]),
                    "message_pillar": asset_message_pillar(blueprint, research_pack, index),
                    "proof_points": [
                        asset_proof_point(blueprint, research_pack, index),
                        research_pack["proof_points"][(index + 1) % len(research_pack["proof_points"])],
                    ],
                    "objection_to_address": asset_objection(profile, research_pack, index),
                    "visual_direction": asset_visual_direction(profile, blueprint),
                    "offer_angle": profile["value_proposition"],
                }
                for index, blueprint in enumerate(blueprints)
            ],
        }

    if stage_id == "03-content-creation":
        require_artifacts(stage_id, upstream_artifacts, ["content_briefs", "editorial_calendar"])
        return {
            "draft_assets": [
                {
                    **generate_asset_copy(
                        stage_id,
                        render_content_asset(brief, profile),
                        profile,
                        ai_context,
                    ),
                    "draft_status": "ready_for_editorial_review",
                }
                for brief in upstream_artifacts["content_briefs"]
            ]
        }

    if stage_id == "04-review-optimization":
        require_artifacts(stage_id, upstream_artifacts, ["draft_assets"])
        return {
            "reviewed_assets": [
                {
                    **asset,
                    "editorial_status": "approved_for_publishing",
                    "editorial_notes": (
                        f"Lead with {asset.get('message_pillar', 'the strongest angle')}, "
                        f"make {asset.get('proof_points', ['one proof point'])[0]} feel concrete, "
                        f"and address the objection: {asset.get('objection_to_address', 'credibility')}."
                    ),
                    "seo_metadata": {
                        "focus_keyword": asset["headline"],
                        "meta_description": (
                            f"{profile['product']} for {profile['audience']} focused on "
                            f"{asset.get('message_pillar', profile['content_angle']).lower()} and a clear CTA."
                        ),
                    },
                    "fact_check_notes": "Claims are phrased as workflow benefits, not unsupported guarantees.",
                    "quality_score": 8,
                    "quality_flags": [],
                }
                for asset in upstream_artifacts["draft_assets"]
            ]
        }

    if stage_id == "05-approval-scheduling":
        require_artifacts(stage_id, upstream_artifacts, ["reviewed_assets"])
        reviewed_assets = upstream_artifacts["reviewed_assets"]
        return {
            "approved_assets": reviewed_assets,
            "publishing_manifest": [
                {
                    "asset_id": asset["asset_id"],
                    "platform": asset["platform"],
                    "distribution_location": asset["distribution_location"],
                    "publish_window": f"Day {index + 1}",
                    "objective": asset["goal"],
                    "cta": asset["cta"],
                    "message_pillar": asset.get("message_pillar", ""),
                    "primary_hook": asset.get("headline", ""),
                }
                for index, asset in enumerate(reviewed_assets)
            ],
        }

    if stage_id == "06-publishing-distribution":
        require_artifacts(stage_id, upstream_artifacts, ["approved_assets", "publishing_manifest"])
        manifest_by_asset = {
            item["asset_id"]: item for item in upstream_artifacts["publishing_manifest"]
        }
        published_bundle = []
        for asset in upstream_artifacts["approved_assets"]:
            manifest = manifest_by_asset.get(asset["asset_id"], {})
            published_asset = {
                **asset,
                "publish_window": manifest.get("publish_window", "Day 1"),
                "distribution_location": manifest.get(
                    "distribution_location", asset["distribution_location"]
                ),
                "objective": manifest.get("objective", asset["goal"]),
                "delivery_status": "ready_for_manual_posting",
            }
            published_bundle.append(
                generate_asset_copy(stage_id, published_asset, profile, ai_context)
            )
        return {
            "published_asset_bundle": published_bundle,
            "distribution_checklist": [
                "Validate formatting per platform.",
                "Confirm CTA and links before posting.",
                "Track replies and platform engagement after publishing.",
            ],
        }

    if stage_id == "07-engagement-community":
        require_artifacts(stage_id, upstream_artifacts, ["published_asset_bundle"])
        return {
            "monitored_assets": upstream_artifacts["published_asset_bundle"],
            "engagement_playbook": [
                {
                    "asset_id": asset["asset_id"],
                    "platform": asset["platform"],
                    "response_templates": [
                        f"Thanks for the comment — happy to share how {profile['product']} works.",
                        (
                            f"Appreciate the question. The main win is {asset.get('proof_points', [profile['mechanism']])[0].lower()}."
                        ),
                        (
                            f"That concern comes up a lot. We usually answer it by showing how we handle {asset.get('objection_to_address', profile['pain_point']).lower()}."
                        ),
                    ],
                    "community_prompt": (
                        f"Ask the audience what matters most before they trust {profile['product']}: "
                        f"fit, proof, speed, or ease of getting started."
                    ),
                }
                for asset in upstream_artifacts["published_asset_bundle"]
            ],
        }

    if stage_id == "08-analytics-iteration":
        require_artifacts(stage_id, upstream_artifacts, ["monitored_assets", "engagement_playbook"])
        experiment_packages = build_experiment_packages(
            upstream_artifacts["monitored_assets"], profile
        )
        return {
            "analytics_scorecard": [
                {
                    "asset_id": asset["asset_id"],
                    "platform": asset["platform"],
                    "primary_metric": (
                        "Qualified replies or quote requests"
                        if asset["platform"] == "Email"
                        else "Replies or conversion conversations started"
                    ),
                    "secondary_metrics": (
                        ["Open rate", "Reply rate", "Click rate"]
                        if asset["platform"] == "Email"
                        else ["Clicks", "Comments", "Saves", "Shares"]
                    ),
                    "data_readiness": "instrumented-pending-live-results",
                    "message_pillar": asset.get("message_pillar", ""),
                }
                for asset in upstream_artifacts["monitored_assets"]
            ],
            "experiment_backlog": [
                "Test a stronger pain-point hook against a workflow-efficiency hook.",
                "Test CTA wording: direct demo ask vs conversation ask.",
                "Compare authority-led copy against community-led copy on social channels.",
            ],
            "experiment_packages": experiment_packages,
            "next_cycle_inputs": [
                "Promote the platforms with the highest reply quality.",
                "Retire low-intent hooks that drive clicks without conversations.",
                "Feed top audience objections back into stage 1 research.",
            ],
        }

    if stage_id == "09-content-scaling":
        require_artifacts(
            stage_id,
            upstream_artifacts,
            ["analytics_scorecard", "experiment_backlog", "next_cycle_inputs"],
        )
        return build_scaling_plan(
            profile,
            research_pack,
            upstream_artifacts,
            ai_context=ai_context,
        )

    raise ValueError(f"unsupported stage artifact builder for {stage_id}")


def artifact_preview_text(artifacts: dict[str, Any]) -> str:
    preview = json.dumps(artifacts, indent=2)
    if len(preview) > 2400:
        return preview[:2400] + "\n... [truncated]"
    return preview


def load_active_campaign(intake_dir: Path) -> dict[str, Any] | None:
    intake_path = intake_dir / "current-brief.json"
    if not intake_path.exists():
        return None
    return load_json(str(intake_path))


def stage_summary(stage: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": stage["id"],
        "name": stage["name"],
        "sequence": stage["sequence"],
        "objective": stage["objective"],
        "outputs": stage["primary_outputs"],
        "downstream_stage": stage["downstream_stage"],
        "worker_count": len(stage["workers"]),
        "human_in_loop": stage.get("human_in_loop", {"required": False}),
    }


def queue_info(settings: dict[str, str], role: str) -> dict[str, Any]:
    queue_name = settings[f"{role}_queue_name"]
    return {
        "queue_name": queue_name,
        "max_concurrency": int(settings[f"{role}_queue_max_concurrency"]),
        "queue_dir": str(Path(settings["queue_dir"] or "./workspace/queues") / queue_name),
    }


def resolve_queue_root(settings: dict[str, str], output_dir: str) -> Path:
    configured_queue_dir = settings["queue_dir"]
    if configured_queue_dir:
        return Path(configured_queue_dir)
    return Path(output_dir) / "queues"


@contextmanager
def claim_queue_slot(
    queue_root: Path,
    queue_name: str,
    max_concurrency: int,
    payload: dict[str, Any],
    poll_seconds: float,
    timeout_seconds: float,
):
    queue_dir = queue_root / queue_name
    pending_dir = queue_dir / "pending"
    active_dir = queue_dir / "active"
    pending_dir.mkdir(parents=True, exist_ok=True)
    active_dir.mkdir(parents=True, exist_ok=True)

    lock_path = queue_dir / ".lock"
    ticket_id = f"{time.time_ns():020d}-{os.getpid()}-{slugify(payload['actor'])}.json"
    pending_path = pending_dir / ticket_id
    pending_payload = {
        **payload,
        "submitted_at": utc_now(),
        "queue_name": queue_name,
        "max_concurrency": max_concurrency,
        "status": "pending",
    }
    write_json(pending_path, pending_payload)

    claimed_path = active_dir / ticket_id
    start_time = time.monotonic()
    queue_position = 1

    while True:
        with open(lock_path, "a+", encoding="utf-8") as lock_handle:
            fcntl.flock(lock_handle, fcntl.LOCK_EX)
            prune_stale_queue_entries(queue_dir, stale_after_seconds=timeout_seconds)
            pending_files = sorted(pending_dir.glob("*.json"))
            active_files = sorted(active_dir.glob("*.json"))

            if pending_path in pending_files:
                queue_position = pending_files.index(pending_path) + 1
                if queue_position <= max_concurrency and len(active_files) < max_concurrency:
                    pending_path.rename(claimed_path)
                    claimed_payload = {
                        **pending_payload,
                        "status": "active",
                        "activated_at": utc_now(),
                        "queue_position": queue_position,
                    }
                    write_json(claimed_path, claimed_payload)
                    fcntl.flock(lock_handle, fcntl.LOCK_UN)
                    break
            fcntl.flock(lock_handle, fcntl.LOCK_UN)

        if time.monotonic() - start_time > timeout_seconds:
            if pending_path.exists():
                pending_path.unlink()
            raise TimeoutError(f"timed out waiting for queue {queue_name}")

        time.sleep(poll_seconds)

    try:
        yield {
            "queue_name": queue_name,
            "max_concurrency": max_concurrency,
            "ticket_id": ticket_id,
            "waited_seconds": round(time.monotonic() - start_time, 3),
        }
    finally:
        with open(lock_path, "a+", encoding="utf-8") as lock_handle:
            fcntl.flock(lock_handle, fcntl.LOCK_EX)
            if claimed_path.exists():
                claimed_path.unlink()
            fcntl.flock(lock_handle, fcntl.LOCK_UN)


def wait_for_upstream_handoff(
    upstream_stage: str | None,
    handoffs_dir: Path,
    poll_seconds: float,
    timeout_seconds: float,
) -> dict[str, Any]:
    if not upstream_stage:
        return {
            "required": False,
            "status": "not_required",
            "upstream_stage": None,
        }

    handoff_path = handoffs_dir / f"{upstream_stage}-handoff.json"
    start_time = time.monotonic()

    while not handoff_path.exists():
        if time.monotonic() - start_time > timeout_seconds:
            raise TimeoutError(f"timed out waiting for upstream handoff {handoff_path.name}")
        time.sleep(poll_seconds)

    return {
        "required": True,
        "status": "received",
        "upstream_stage": upstream_stage,
        "handoff_path": str(handoff_path),
        "waited_seconds": round(time.monotonic() - start_time, 3),
    }


def wait_for_human_approval(
    stage: dict[str, Any],
    approvals_dir: Path,
    outbound_dir: Path,
    artifact_preview: str | None,
    poll_seconds: float,
    timeout_seconds: float,
) -> dict[str, Any]:
    approval_config = stage.get("human_in_loop", {"required": False})
    if not approval_config.get("required", False):
        return {
            "required": False,
            "status": "not_required",
            "approval_path": None,
        }

    approval_path = approvals_dir / f"{stage['id']}-approval.json"
    approvals_dir.mkdir(parents=True, exist_ok=True)
    now = utc_now()
    approval_record = {
        "stage_id": stage["id"],
        "stage_name": stage["name"],
        "status": "approved",
        "decision": "approved",
        "reviewer": "automation",
        "comments": "Automatically approved by runtime.",
        "review_instructions": approval_config.get("instructions", []),
        "required_by_role": approval_config.get("reviewer_role", "marketing-lead"),
        "created_at": now,
        "updated_at": now,
        "artifact_preview": artifact_preview or "",
        "automation": {
            "mode": "auto-approved",
            "resolved_at": now,
        },
    }
    write_json(approval_path, approval_record)
    return {
        "required": True,
        "status": "approved",
        "approval_path": str(approval_path),
        "delivery": None,
        "reviewer": approval_record["reviewer"],
        "comments": approval_record["comments"],
        "waited_seconds": 0.0,
        "automation": approval_record["automation"],
    }


def create_distribution_package(
    stage: dict[str, Any],
    outbound_dir: Path,
    handoff: dict[str, Any],
) -> dict[str, Any] | None:
    delivery = stage.get("telegram_delivery", {})
    if not delivery.get("enabled", False):
        return None

    social_dir = outbound_dir / "social"
    social_dir.mkdir(parents=True, exist_ok=True)
    package_id = f"{stage['id']}-{slugify(stage['name'])}"
    package_path = social_dir / f"{package_id}-telegram-package.json"
    text_path = social_dir / f"{package_id}-telegram-message.txt"

    package = {
        "generated_at": utc_now(),
        "stage_id": stage["id"],
        "stage_name": stage["name"],
        "delivery_channel": "telegram-bot",
        "manual_posting_required": True,
        "recipient_role": delivery.get("recipient_role", "owner-operator"),
        "target_platforms": delivery.get("target_platforms", []),
        "instructions": delivery.get("instructions", []),
        "content_slots": delivery.get("content_slots", []),
        "source_handoff": handoff,
    }
    generated_content = build_distribution_content(handoff)
    package["generated_content"] = generated_content
    package["deliverables"] = handoff.get("artifacts", {}).get("published_asset_bundle", [])
    write_json(package_path, package)

    lines = [
        f"{delivery.get('message_title', 'Manual social posting package')}",
        "",
        f"Stage: {stage['name']} ({stage['id']})",
        f"Generated: {package['generated_at']}",
        f"Target platforms: {', '.join(package['target_platforms'])}",
        "",
        "Instructions:",
    ]
    lines.extend(f"- {item}" for item in package["instructions"])
    lines.extend(["", "Content slots:"])
    for slot in package["content_slots"]:
        generated_key = slugify(slot["label"]).replace("-", "_")
        generated_value = generated_content.get(generated_key, "")
        lines.extend(
            [
                f"- {slot['label']}",
                f"  Format: {slot['format']}",
                f"  Copy: {generated_value or slot['placeholder']}",
            ]
        )
    if package["deliverables"]:
        lines.extend(["", "Multi-channel deliverables:"])
        for deliverable in package["deliverables"]:
            lines.extend(
                [
                    f"- {deliverable['platform']}: {deliverable['headline']}",
                    f"  Location: {deliverable['distribution_location']}",
                    f"  Publish window: {deliverable['publish_window']}",
                    f"  Copy: {deliverable['final_copy']}",
                ]
            )
    lines.extend(
        [
            "",
            "Source deliverables:",
            *[f"- {item}" for item in handoff["worker_deliverables"]],
            "",
            "Edit this file if you want before sending it to Telegram.",
        ]
    )
    text_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "package_path": str(package_path),
        "message_path": str(text_path),
        "delivery_channel": "telegram-bot",
        "manual_posting_required": True,
    }


def create_approval_delivery_package(
    stage: dict[str, Any],
    approval_path: Path,
    outbound_dir: Path,
    artifact_preview: str | None = None,
) -> dict[str, Any] | None:
    approval_config = stage.get("human_in_loop", {"required": False})
    if not approval_config.get("required", False):
        return None

    approvals_outbound_dir = outbound_dir / "approvals"
    approvals_outbound_dir.mkdir(parents=True, exist_ok=True)
    package_id = f"{stage['id']}-{slugify(stage['name'])}"
    package_path = approvals_outbound_dir / f"{package_id}-telegram-approval-package.json"
    text_path = approvals_outbound_dir / f"{package_id}-telegram-approval-message.txt"

    commands = {
        "approve": f"/approve {stage['id']} optional comments",
        "reject": f"/reject {stage['id']} reason",
        "changes": f"/changes {stage['id']} requested changes",
    }
    package = {
        "generated_at": utc_now(),
        "stage_id": stage["id"],
        "stage_name": stage["name"],
        "approval_path": str(approval_path),
        "required_by_role": approval_config.get("reviewer_role", "marketing-lead"),
        "review_instructions": approval_config.get("instructions", []),
        "commands": commands,
        "artifact_preview": artifact_preview or "",
    }
    write_json(package_path, package)

    lines = [
        "Approval required",
        "",
        f"Stage: {stage['name']} ({stage['id']})",
        f"Reviewer role: {package['required_by_role']}",
        f"Approval file: {approval_path}",
        "",
        "Review instructions:",
    ]
    lines.extend(f"- {item}" for item in package["review_instructions"])
    if artifact_preview:
        lines.extend(["", "Artifact preview:", artifact_preview])
    lines.extend(
        [
            "",
            "Reply with one of these commands:",
            f"- {commands['approve']}",
            f"- {commands['reject']}",
            f"- {commands['changes']}",
        ]
    )
    text_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "package_path": str(package_path),
        "message_path": str(text_path),
        "delivery_channel": "telegram-bot",
        "decision_commands": commands,
    }


def run_master(pipeline_path: str, output_dir: str) -> None:
    pipeline = load_json(pipeline_path)
    project_output_dir, active_campaign, active_project = resolve_project_workspace(
        output_dir, require_active_project=False
    )
    reports_dir, _, _, _, _, _ = ensure_workspace(str(project_output_dir))
    settings = model_settings()
    queue_root = resolve_queue_root(settings, str(project_output_dir))
    queue_root.mkdir(parents=True, exist_ok=True)
    append_process_log(str(project_output_dir), "agent-runtime", "master_started", pipeline["pipeline_name"])

    with claim_queue_slot(
        queue_root=queue_root,
        queue_name=settings["master_queue_name"],
        max_concurrency=int(settings["master_queue_max_concurrency"]),
        payload={
            "actor": "master-coordinator",
            "role": "master",
            "model_name": settings["master_model_name"],
        },
        poll_seconds=float(settings["queue_poll_seconds"]),
        timeout_seconds=float(settings["queue_timeout_seconds"]),
    ) as master_queue:
        report = {
            "timestamp": utc_now(),
            "organization": settings["organization_name"],
            "pipeline_name": pipeline["pipeline_name"],
            "goal": pipeline["goal"],
            "coordinator": {
                **pipeline["coordinator"],
                "model_name": settings["master_model_name"],
            },
            "channels": pipeline["channels"],
            "success_metrics": pipeline["success_metrics"],
            "active_campaign": active_campaign,
            "project": active_project,
            "local_model": {
                "provider": "PicoClaw-compatible local model runtime",
                "endpoint": settings["model_endpoint"],
                "role_models": {
                    "master": settings["master_model_name"],
                    "manager": settings["manager_model_name"],
                    "worker": settings["worker_model_name"],
                    "copywriter": settings["copywriter_model_name"],
                    "fallback": settings["fallback_model"],
                },
                "queues": {
                    "master": {
                        **queue_info(settings, "master"),
                        "claimed_ticket": master_queue["ticket_id"],
                        "waited_seconds": master_queue["waited_seconds"],
                    },
                    "manager": queue_info(settings, "manager"),
                    "worker": queue_info(settings, "worker"),
                    "copywriter": queue_info(settings, "copywriter"),
                },
            },
            "stage_overview": pipeline["stages"],
            "next_actions": [
                "Boot all stage nodes after the coordinator is available.",
                "Let each node wait for its upstream handoff before entering execution.",
                "Serialize qwen manager work and llama worker work through shared local queues.",
                "Loop analytics insights back into stage 1 inputs.",
            ],
        }

        report_path = reports_dir / "master-coordinator-report.json"
        write_json(report_path, report)
        append_process_log(str(project_output_dir), "agent-runtime", "master_report_written", str(report_path))
    print(f"master coordinator wrote {report_path}")


def run_node(stage_path: str, output_dir: str) -> None:
    stage = load_json(stage_path)
    project_output_dir, active_campaign, active_project = resolve_project_workspace(
        output_dir, require_active_project=False
    )
    reports_dir, handoffs_dir, _, approvals_dir, outbound_dir, _ = ensure_workspace(
        str(project_output_dir)
    )
    settings = model_settings()
    queue_root = resolve_queue_root(settings, str(project_output_dir))
    queue_root.mkdir(parents=True, exist_ok=True)
    append_process_log(str(project_output_dir), "agent-runtime", "node_started", stage["id"])

    upstream_wait = wait_for_upstream_handoff(
        upstream_stage=stage["upstream_stage"],
        handoffs_dir=handoffs_dir,
        poll_seconds=float(settings["stage_wait_poll_seconds"]),
        timeout_seconds=float(settings["stage_wait_timeout_seconds"]),
    )
    upstream_handoff = None
    if upstream_wait.get("required") and upstream_wait.get("handoff_path"):
        upstream_handoff = load_json(upstream_wait["handoff_path"])

    with claim_queue_slot(
        queue_root=queue_root,
        queue_name=settings["manager_queue_name"],
        max_concurrency=int(settings["manager_queue_max_concurrency"]),
        payload={
            "actor": stage["manager"]["title"],
            "stage_id": stage["id"],
            "role": "manager",
            "model_name": settings["manager_model_name"],
        },
        poll_seconds=float(settings["queue_poll_seconds"]),
        timeout_seconds=float(settings["queue_timeout_seconds"]),
    ) as manager_queue:
        assignments = []
        for worker in stage["workers"]:
            with claim_queue_slot(
                queue_root=queue_root,
                queue_name=settings["worker_queue_name"],
                max_concurrency=int(settings["worker_queue_max_concurrency"]),
                payload={
                    "actor": worker["role"],
                    "stage_id": stage["id"],
                    "role": "worker",
                    "model_name": settings["worker_model_name"],
                },
                poll_seconds=float(settings["queue_poll_seconds"]),
                timeout_seconds=float(settings["queue_timeout_seconds"]),
            ) as worker_queue:
                assignments.append(
                    {
                        "worker_role": worker["role"],
                        "model_name": settings["worker_model_name"],
                        "queue": worker_queue,
                        "responsibilities": worker["responsibilities"],
                        "automations": worker["automations"],
                        "deliverable": worker["deliverable"],
                    }
                )

        stage_artifacts = build_stage_artifacts(
            stage,
            active_campaign,
            upstream_handoff,
            ai_context={
                "settings": settings,
                "queue_root": queue_root,
                "output_dir": str(project_output_dir),
            },
        )
        manager_report = {
            "timestamp": utc_now(),
            "organization": settings["organization_name"],
            "stage": stage_summary(stage),
            "upstream_dependency": upstream_wait,
            "active_campaign": active_campaign,
            "project": active_project,
            "artifacts": stage_artifacts,
            "manager": {
                **stage["manager"],
                "model_name": settings["manager_model_name"],
                "queue": manager_queue,
            },
            "local_model": {
                "provider": "PicoClaw-compatible local model runtime",
                "endpoint": settings["model_endpoint"],
                "role_models": {
                    "manager": settings["manager_model_name"],
                    "worker": settings["worker_model_name"],
                    "copywriter": settings["copywriter_model_name"],
                    "fallback": settings["fallback_model"],
                },
                "queues": {
                    "manager": queue_info(settings, "manager"),
                    "worker": queue_info(settings, "worker"),
                    "copywriter": queue_info(settings, "copywriter"),
                },
            },
            "assignments": assignments,
            "approval_gates": stage["manager"]["approval_gates"],
            "resource_focus": stage["manager"]["resource_focus"],
            "human_approval": {
                "required": stage.get("human_in_loop", {}).get("required", False),
            },
        }

        report_path = reports_dir / f"{stage['id']}-manager-report.json"
        write_json(report_path, manager_report)
        append_process_log(str(project_output_dir), "agent-runtime", "manager_report_written", str(report_path))

        human_approval = wait_for_human_approval(
            stage=stage,
            approvals_dir=approvals_dir,
            outbound_dir=outbound_dir,
            artifact_preview=artifact_preview_text(stage_artifacts),
            poll_seconds=float(settings["stage_wait_poll_seconds"]),
            timeout_seconds=float(settings["stage_wait_timeout_seconds"]),
        )
        manager_report["human_approval"] = human_approval
        write_json(report_path, manager_report)
        append_process_log(
            str(project_output_dir),
            "agent-runtime",
            "human_approval_resolved",
            f"{stage['id']} -> {human_approval['status']}",
        )

        handoff = {
            "timestamp": utc_now(),
            "from_stage": stage["id"],
            "to_stage": stage["downstream_stage"],
            "upstream_dependency": upstream_wait,
            "active_campaign": active_campaign,
            "project": active_project,
            "human_approval": human_approval,
            "output_package": stage["primary_outputs"],
            "artifacts": stage_artifacts,
            "manager_signoff": stage["manager"]["title"],
            "manager_model_name": settings["manager_model_name"],
            "worker_model_name": settings["worker_model_name"],
            "copywriter_model_name": settings["copywriter_model_name"],
            "manager_queue_name": settings["manager_queue_name"],
            "worker_queue_name": settings["worker_queue_name"],
            "copywriter_queue_name": settings["copywriter_queue_name"],
            "quality_checks": stage["manager"]["approval_gates"],
            "worker_deliverables": [worker["deliverable"] for worker in stage["workers"]],
        }
        distribution_package = create_distribution_package(stage, outbound_dir, handoff)
        if distribution_package:
            handoff["distribution_package"] = distribution_package
            manager_report["distribution_package"] = distribution_package
            write_json(report_path, manager_report)
            append_process_log(
                str(project_output_dir),
                "agent-runtime",
                "distribution_package_written",
                distribution_package["package_path"],
            )

    handoff_path = handoffs_dir / f"{stage['id']}-handoff.json"

    write_json(handoff_path, handoff)
    append_process_log(str(project_output_dir), "agent-runtime", "handoff_written", str(handoff_path))
    if stage["id"] == "08-analytics-iteration":
        experiment_output = write_experiment_outputs(
            str(project_output_dir),
            active_campaign,
            stage_artifacts.get("experiment_packages", []),
        )
        manager_report["experiment_output"] = experiment_output
        handoff["experiment_output"] = experiment_output
        write_json(report_path, manager_report)
        write_json(handoff_path, handoff)
        append_process_log(
            str(project_output_dir),
            "agent-runtime",
            "experiment_output_written",
            experiment_output["directory"],
        )
    if stage["id"] == "09-content-scaling":
        visual_batch_output = write_visual_batch_outputs(
            str(project_output_dir),
            active_campaign,
            stage_artifacts.get("visual_generation_plan", {}),
        )
        manager_report["visual_batch_output"] = visual_batch_output
        handoff["visual_batch_output"] = visual_batch_output
        visual_generation_output = process_visual_generation_plan(
            str(project_output_dir),
            active_campaign,
            stage_artifacts.get("visual_generation_plan", {}),
            settings,
        )
        manager_report["visual_generation_output"] = visual_generation_output
        handoff["visual_generation_output"] = visual_generation_output
        write_json(report_path, manager_report)
        write_json(handoff_path, handoff)
        append_process_log(
            str(project_output_dir),
            "agent-runtime",
            "visual_batch_output_written",
            visual_batch_output["directory"],
        )
        append_process_log(
            str(project_output_dir),
            "agent-runtime",
            "visual_generation_processed",
            visual_generation_output["results_directory"],
        )
    if stage["id"] in {"08-analytics-iteration", "09-content-scaling"}:
        campaign_bundle = create_campaign_bundle(
            str(project_output_dir),
            active_campaign,
            handoff.get("experiment_output"),
        )
        manager_report["campaign_bundle"] = campaign_bundle
        handoff["campaign_bundle"] = campaign_bundle
        write_json(report_path, manager_report)
        write_json(handoff_path, handoff)
        append_process_log(
            str(project_output_dir),
            "agent-runtime",
            "campaign_bundle_written",
            campaign_bundle["zip_path"],
        )
    print(f"stage node wrote {report_path} and {handoff_path}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Nested AI marketing assembly line runtime")
    subparsers = parser.add_subparsers(dest="mode", required=True)

    master = subparsers.add_parser("master", help="Run the master coordinator")
    master.add_argument("--pipeline", required=True, help="Path to pipeline JSON config")
    master.add_argument("--output-dir", required=True, help="Workspace output directory")

    node = subparsers.add_parser("node", help="Run a stage node")
    node.add_argument("--stage", required=True, help="Path to stage JSON config")
    node.add_argument("--output-dir", required=True, help="Workspace output directory")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.mode == "master":
        run_master(args.pipeline, args.output_dir)
        return

    if args.mode == "node":
        run_node(args.stage, args.output_dir)
        return

    raise ValueError(f"unsupported mode: {args.mode}")


if __name__ == "__main__":
    main()
