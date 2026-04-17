import importlib.util
import json
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock


def load_agent_runtime():
    runtime_path = (
        Path(__file__).resolve().parents[1] / "agent-runtime" / "agent_runtime.py"
    )
    spec = importlib.util.spec_from_file_location("agent_runtime", runtime_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


agent_runtime = load_agent_runtime()


class AgentRuntimeTests(unittest.TestCase):
    def test_resolve_project_workspace_creates_project_directory_from_current_brief(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            intake_dir = workspace / "intake"
            intake_dir.mkdir(parents=True, exist_ok=True)
            active_campaign = {
                "created_at": "2026-04-15T12:00:00+00:00",
                "source": "telegram",
                "product_name": "Picoclaw",
                "product_description": "a local AI CRM for plumbers",
                "product_brief": "Picoclaw",
            }
            (intake_dir / "current-brief.json").write_text(
                json.dumps(active_campaign),
                encoding="utf-8",
            )

            project_root, resolved_campaign, project_record = agent_runtime.resolve_project_workspace(
                temp_dir,
                require_active_project=True,
            )

            self.assertEqual(resolved_campaign["product_name"], "Picoclaw")
            self.assertEqual(project_root, Path(project_record["project_root"]))
            self.assertEqual(project_root.parent.name, "projects")
            self.assertEqual(project_record["project_relative_path"], f"projects/{project_root.name}")
            self.assertTrue((intake_dir / "active-project.json").exists())
            self.assertTrue((project_root / "project.json").exists())
            self.assertTrue((project_root / "intake" / "current-brief.json").exists())
            self.assertIn("picoclaw", project_record["project_id"])

    def test_resolve_project_workspace_reuses_existing_active_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            intake_dir = workspace / "intake"
            intake_dir.mkdir(parents=True, exist_ok=True)
            active_campaign = {
                "created_at": "2026-04-15T12:00:00+00:00",
                "source": "telegram",
                "product_name": "Picoclaw",
                "product_brief": "Picoclaw",
            }
            project_root = workspace / "projects" / "20260415t1200000000z-picoclaw"
            project_root.mkdir(parents=True, exist_ok=True)
            (intake_dir / "current-brief.json").write_text(
                json.dumps(active_campaign),
                encoding="utf-8",
            )
            (intake_dir / "active-project.json").write_text(
                json.dumps(
                    {
                        "project_id": "20260415t1200000000z-picoclaw",
                        "project_slug": "20260415t1200000000z-picoclaw",
                        "project_relative_path": "projects/20260415t1200000000z-picoclaw",
                        "project_root": str(project_root),
                        "created_at": "2026-04-15T12:00:00+00:00",
                        "active_campaign": active_campaign,
                    }
                ),
                encoding="utf-8",
            )

            resolved_root, resolved_campaign, project_record = agent_runtime.resolve_project_workspace(
                temp_dir,
                require_active_project=True,
            )

            self.assertEqual(resolved_root, project_root)
            self.assertEqual(resolved_campaign["product_name"], "Picoclaw")
            self.assertEqual(project_record["project_id"], "20260415t1200000000z-picoclaw")

    def test_marketing_brief_joins_product_name_and_description(self):
        handoff = {
            "active_campaign": {
                "product_name": "Picoclaw",
                "product_description": "a local AI CRM for plumbers that follows up with leads automatically",
                "product_brief": "Picoclaw",
            }
        }

        self.assertEqual(
            agent_runtime.marketing_brief(handoff),
            "Picoclaw a local AI CRM for plumbers that follows up with leads automatically",
        )

    def test_campaign_profile_uses_product_name_with_description_context(self):
        profile = agent_runtime.campaign_profile_from_active_campaign(
            {
                "product_name": "Picoclaw",
                "product_description": "an AI appointment setter for roofing companies with SMS follow-up and lead qualification",
                "product_brief": "Picoclaw",
            }
        )

        self.assertEqual(profile["product_display"], "Picoclaw")
        self.assertEqual(profile["category"], "b2b-automation")
        self.assertIn("roofing companies", profile["audience"])
        self.assertIn("SMS", profile["mechanism"])

    def test_create_distribution_package_writes_telegram_payloads(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            outbound_dir = Path(temp_dir) / "outbound"
            stage = {
                "id": "06-publishing-distribution",
                "name": "Publishing & Distribution",
                "telegram_delivery": {
                    "enabled": True,
                    "recipient_role": "owner-operator",
                    "message_title": "Manual social posting package",
                    "target_platforms": [
                        "Telegram review inbox",
                        "Manual posting destinations",
                    ],
                    "instructions": [
                        "Review the package and finalize any social copy edits.",
                        "Post manually to your social accounts after approval.",
                    ],
                    "content_slots": [
                        {
                            "label": "Primary social caption",
                            "format": "short-form post",
                            "placeholder": "Add the final social caption here before sending.",
                        }
                    ],
                },
            }
            handoff = {
                "worker_deliverables": ["Live publishing record", "Repurposed asset bundle"],
                "active_campaign": {
                    "product_brief": "AI appointment setter for roofing companies with SMS follow-up and lead qualification."
                },
                "artifacts": {
                    "published_asset_bundle": [
                        {
                            "asset_id": "linkedin-authority-post",
                            "platform": "LinkedIn",
                            "headline": "LinkedIn authority post",
                            "distribution_location": "LinkedIn company page",
                            "publish_window": "Day 1",
                            "final_copy": "LinkedIn copy",
                        },
                        {
                            "asset_id": "x-thread-speed-to-lead",
                            "platform": "X",
                            "headline": "X thread",
                            "distribution_location": "x.com brand account",
                            "publish_window": "Day 2",
                            "final_copy": "X thread copy",
                        },
                        {
                            "asset_id": "facebook-conversion-post",
                            "platform": "Facebook",
                            "headline": "Facebook post",
                            "distribution_location": "Facebook business page",
                            "publish_window": "Day 3",
                            "final_copy": "Facebook copy",
                        },
                        {
                            "asset_id": "email-newsletter-offer",
                            "platform": "Email",
                            "headline": "Email newsletter",
                            "distribution_location": "Email list",
                            "publish_window": "Day 4",
                            "final_copy": "Email copy",
                        },
                        {
                            "asset_id": "blog-outline-evergreen",
                            "platform": "Website Blog",
                            "headline": "Blog outline",
                            "distribution_location": "Website blog",
                            "publish_window": "Day 5",
                            "final_copy": "Blog copy",
                        },
                    ]
                },
            }

            package = agent_runtime.create_distribution_package(stage, outbound_dir, handoff)

            self.assertIsNotNone(package)
            package_path = Path(package["package_path"])
            message_path = Path(package["message_path"])
            self.assertTrue(package_path.exists())
            self.assertTrue(message_path.exists())

            package_payload = json.loads(package_path.read_text())
            self.assertEqual(package_payload["stage_id"], "06-publishing-distribution")
            self.assertTrue(package_payload["manual_posting_required"])
            self.assertEqual(
                package_payload["target_platforms"],
                ["Telegram review inbox", "Manual posting destinations"],
            )
            self.assertIn("generated_content", package_payload)
            self.assertEqual(len(package_payload["deliverables"]), 5)

            message_text = message_path.read_text()
            self.assertIn("Manual social posting package", message_text)
            self.assertIn("Primary social caption", message_text)
            self.assertIn("Live publishing record", message_text)
            self.assertIn("Multi-channel deliverables:", message_text)
            self.assertIn("LinkedIn company page", message_text)
            self.assertNotIn("Placeholder:", message_text)

    def test_create_approval_delivery_package_writes_telegram_commands(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            approval_path = workspace / "approvals" / "04-review-optimization-approval.json"
            approval_path.parent.mkdir(parents=True, exist_ok=True)
            approval_path.write_text("{}", encoding="utf-8")
            outbound_dir = workspace / "outbound"

            stage = {
                "id": "04-review-optimization",
                "name": "Review, Edit & Optimization",
                "human_in_loop": {
                    "required": True,
                    "reviewer_role": "editorial-lead",
                    "instructions": [
                        "Approve brand voice, accuracy, and editorial quality.",
                        "Reject if any claim still needs fact-checking.",
                    ],
                },
            }

            package = agent_runtime.create_approval_delivery_package(
                stage, approval_path, outbound_dir, '{"example":"preview"}'
            )

            self.assertIsNotNone(package)
            package_path = Path(package["package_path"])
            message_path = Path(package["message_path"])
            self.assertTrue(package_path.exists())
            self.assertTrue(message_path.exists())

            package_payload = json.loads(package_path.read_text())
            self.assertEqual(package_payload["required_by_role"], "editorial-lead")
            self.assertEqual(
                package_payload["commands"]["approve"],
                "/approve 04-review-optimization optional comments",
            )
            self.assertEqual(package_payload["artifact_preview"], '{"example":"preview"}')

            message_text = message_path.read_text()
            self.assertIn("Approval required", message_text)
            self.assertIn("/reject 04-review-optimization reason", message_text)
            self.assertIn("Reject if any claim still needs fact-checking.", message_text)
            self.assertIn("Artifact preview:", message_text)

    def test_wait_for_human_approval_auto_approves_required_stage(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            approvals_dir = workspace / "approvals"
            outbound_dir = workspace / "outbound"
            stage = {
                "id": "08-analytics-iteration",
                "name": "Analytics & Iteration",
                "human_in_loop": {
                    "required": True,
                    "reviewer_role": "growth-lead",
                    "instructions": [
                        "Approve which insights should influence the next cycle.",
                    ],
                },
            }

            result = agent_runtime.wait_for_human_approval(
                stage=stage,
                approvals_dir=approvals_dir,
                outbound_dir=outbound_dir,
                artifact_preview='{"ok":true}',
                poll_seconds=0.01,
                timeout_seconds=0.1,
            )

            approval_path = approvals_dir / "08-analytics-iteration-approval.json"
            self.assertEqual(result["status"], "approved")
            self.assertEqual(result["reviewer"], "automation")
            self.assertEqual(result["delivery"], None)
            self.assertTrue(approval_path.exists())
            approval_record = json.loads(approval_path.read_text())
            self.assertEqual(approval_record["status"], "approved")
            self.assertEqual(approval_record["decision"], "approved")
            self.assertEqual(approval_record["reviewer"], "automation")
            self.assertEqual(
                approval_record["comments"],
                "Automatically approved by runtime.",
            )
            self.assertEqual(approval_record["automation"]["mode"], "auto-approved")

    def test_build_stage_artifacts_produces_multi_channel_bundle(self):
        stage = {"id": "06-publishing-distribution"}
        active_campaign = {
            "product_brief": "AI appointment setter for roofing companies with SMS follow-up and lead qualification."
        }
        upstream_handoff = {
            "artifacts": {
                "approved_assets": [
                    {
                        "asset_id": blueprint["asset_id"],
                        "platform": blueprint["platform"],
                        "distribution_location": blueprint["distribution_location"],
                        "goal": blueprint["goal"],
                        "headline": blueprint["title"],
                        "cta": "DM ROOF to see the booking flow and qualification script.",
                        "final_copy": "final copy",
                    }
                    for blueprint in agent_runtime.content_asset_blueprints(
                        agent_runtime.derive_campaign_profile(active_campaign["product_brief"])
                    )
                ],
                "publishing_manifest": [
                    {
                        "asset_id": blueprint["asset_id"],
                        "platform": blueprint["platform"],
                        "distribution_location": blueprint["distribution_location"],
                        "publish_window": f"Day {index + 1}",
                        "objective": blueprint["goal"],
                        "cta": "DM ROOF to see the booking flow and qualification script.",
                    }
                    for index, blueprint in enumerate(
                        agent_runtime.content_asset_blueprints(
                            agent_runtime.derive_campaign_profile(active_campaign["product_brief"])
                        )
                    )
                ],
            }
        }

        artifacts = agent_runtime.build_stage_artifacts(stage, active_campaign, upstream_handoff)

        self.assertGreaterEqual(len(artifacts["published_asset_bundle"]), 5)
        self.assertLessEqual(len(artifacts["published_asset_bundle"]), 10)

    def test_sparse_music_brief_produces_music_specific_copy(self):
        profile = agent_runtime.derive_campaign_profile("clarinet")

        self.assertEqual(profile["category"], "music-instrument")
        self.assertEqual(profile["product_display"], "Clarinet")
        self.assertNotEqual(profile["audience"], "buyers")
        self.assertIn("Reply CLARINET", profile["cta"])
        self.assertIn("#Clarinet", profile["hashtags"])

        linkedin_asset = agent_runtime.render_content_asset(
            agent_runtime.content_asset_blueprints(profile)[0], profile
        )
        self.assertIn("tone", linkedin_asset["final_copy"].lower())
        self.assertIn("practice", linkedin_asset["final_copy"].lower())
        self.assertNotIn("pipeline", linkedin_asset["final_copy"].lower())

    def test_custom_parts_brief_produces_custom_fabrication_profile_and_copy(self):
        profile = agent_runtime.derive_campaign_profile("custom 3d parts for tools")

        self.assertEqual(profile["category"], "custom-fabrication")
        self.assertIn("tool makers", profile["audience"])
        self.assertIn("fit check", profile["cta"].lower())

        linkedin_asset = agent_runtime.render_content_asset(
            agent_runtime.content_asset_blueprints(profile)[0], profile
        )
        self.assertIn("fit", linkedin_asset["final_copy"].lower())
        self.assertIn("tool", linkedin_asset["final_copy"].lower())
        self.assertNotIn("lead volume", linkedin_asset["final_copy"].lower())

    def test_retail_description_produces_retail_specific_profile_and_copy(self):
        profile = agent_runtime.campaign_profile_from_active_campaign(
            {
                "product_name": "Zumiez",
                "product_description": (
                    "Zumiez is a store for streetwear, skate shoes, sneakers, skateboards, "
                    "snowboards, accessories, and culture-led retail with fast shipping and easy returns."
                ),
                "product_brief": "zumiez",
            }
        )

        self.assertEqual(profile["category"], "retail-lifestyle")
        self.assertIn("streetwear", profile["audience"])
        self.assertIn("culture", profile["content_angle"])

        email_asset = agent_runtime.render_content_asset(
            agent_runtime.content_asset_blueprints(profile)[3], profile
        )
        self.assertIn("worth grabbing", email_asset["final_copy"].lower())
        self.assertNotIn("lead", email_asset["final_copy"].lower())

    def test_build_copy_prompt_uses_description_and_rewrite_instruction(self):
        profile = agent_runtime.campaign_profile_from_active_campaign(
            {
                "product_name": "Zumiez",
                "product_description": "Streetwear, footwear, skateboards, snowboards, fast shipping, and easy returns.",
                "product_brief": "zumiez",
            }
        )
        asset = {
            "asset_id": "email-newsletter-offer",
            "platform": "Email",
            "content_type": "newsletter",
            "headline": "Email drop roundup for Zumiez",
            "distribution_location": "Email newsletter list",
            "objective": "Drive clicks into featured products and collections",
            "publish_window": "Day 4",
            "buyer_journey_stage": "Solution aware",
            "message_pillar": "New drops and standout products",
            "proof_points": ["A mix of apparel, footwear, and hardgoods"],
            "objection_to_address": "Can I trust the selection enough to order online?",
            "visual_direction": "Use product close-ups and fit shots.",
        }

        prompt = agent_runtime.build_copy_prompt(
            "03-content-creation",
            asset,
            profile,
            "Subject: Placeholder\n\nGeneric copy here.",
        )

        self.assertIn("Product description and catalog detail", prompt)
        self.assertIn("rewrite from scratch", prompt.lower())
        self.assertIn("Streetwear, footwear, skateboards", prompt)

    def test_stage_one_and_two_add_quality_enrichment_fields(self):
        active_campaign = {"product_brief": "custom 3d parts for tools"}
        stage1_artifacts = agent_runtime.build_stage_artifacts(
            {"id": "01-strategy-research"}, active_campaign, None
        )
        self.assertIn("persona_pack", stage1_artifacts)
        self.assertIn("proof_points", stage1_artifacts)
        self.assertGreaterEqual(len(stage1_artifacts["persona_pack"]), 2)

        stage2_artifacts = agent_runtime.build_stage_artifacts(
            {"id": "02-ideation-planning"},
            active_campaign,
            {"artifacts": stage1_artifacts},
        )
        first_brief = stage2_artifacts["content_briefs"][0]
        self.assertIn("proof_points", first_brief)
        self.assertIn("objection_to_address", first_brief)
        self.assertIn("visual_direction", first_brief)
        self.assertIn("buyer_journey_stage", first_brief)

    def test_build_stage_artifacts_uses_local_model_copywriter_when_configured(self):
        profile = agent_runtime.derive_campaign_profile("clarinet")
        content_brief = agent_runtime.content_asset_blueprints(profile)[0]
        ai_context = {
            "settings": {
                "copywriting_enabled": "true",
                "copywriter_model_name": "qwen2.5:7b",
                "copywriter_temperature": "0.7",
                "copywriter_timeout_seconds": "30",
                "copywriter_queue_name": "copywriter-test",
                "copywriter_queue_max_concurrency": "1",
                "queue_poll_seconds": "0.01",
                "queue_timeout_seconds": "5",
                "model_endpoint": "http://localhost:11434",
            },
            "queue_root": Path(tempfile.mkdtemp()),
            "output_dir": tempfile.mkdtemp(),
        }

        with mock.patch.object(
            agent_runtime, "call_local_model", return_value="AI-written clarinet copy"
        ):
            artifacts = agent_runtime.build_stage_artifacts(
                {"id": "03-content-creation"},
                {"product_brief": "clarinet"},
                {
                    "artifacts": {
                        "content_briefs": [
                            {
                                **content_brief,
                                "target_audience": profile["audience"],
                                "problem_to_address": profile["pain_point"],
                                "mechanism_to_highlight": profile["mechanism"],
                                "cta": profile["cta"],
                            }
                        ],
                        "editorial_calendar": [
                            {
                                "asset_id": content_brief["asset_id"],
                                "platform": content_brief["platform"],
                                "publish_window": "Day 1",
                                "goal": content_brief["goal"],
                            }
                        ],
                    }
                },
                ai_context=ai_context,
            )

        draft_asset = artifacts["draft_assets"][0]
        self.assertEqual(draft_asset["final_copy"], "AI-written clarinet copy")
        self.assertEqual(draft_asset["copy_generation"]["source"], "local-model")
        self.assertEqual(draft_asset["copy_generation"]["model_name"], "qwen2.5:7b")

    def test_publishing_stage_uses_local_model_copywriter_when_configured(self):
        profile = agent_runtime.derive_campaign_profile("clarinet")
        blueprint = agent_runtime.content_asset_blueprints(profile)[0]
        ai_context = {
            "settings": {
                "copywriting_enabled": "true",
                "copywriter_model_name": "qwen2.5:7b",
                "copywriter_temperature": "0.7",
                "copywriter_timeout_seconds": "30",
                "copywriter_queue_name": "copywriter-test",
                "copywriter_queue_max_concurrency": "1",
                "queue_poll_seconds": "0.01",
                "queue_timeout_seconds": "5",
                "model_endpoint": "http://localhost:11434",
            },
            "queue_root": Path(tempfile.mkdtemp()),
            "output_dir": tempfile.mkdtemp(),
        }
        approved_asset = {
            **agent_runtime.render_content_asset(blueprint, profile),
            "editorial_status": "approved_for_publishing",
            "editorial_notes": "Polish for launch.",
            "seo_metadata": {"focus_keyword": blueprint["title"]},
            "fact_check_notes": "Grounded claims only.",
        }

        with mock.patch.object(
            agent_runtime, "call_local_model", return_value="AI-polished clarinet publishing copy"
        ):
            artifacts = agent_runtime.build_stage_artifacts(
                {"id": "06-publishing-distribution"},
                {"product_brief": "clarinet"},
                {
                    "artifacts": {
                        "approved_assets": [approved_asset],
                        "publishing_manifest": [
                            {
                                "asset_id": approved_asset["asset_id"],
                                "platform": approved_asset["platform"],
                                "distribution_location": approved_asset["distribution_location"],
                                "publish_window": "Day 1",
                                "objective": approved_asset["goal"],
                                "cta": approved_asset["cta"],
                            }
                        ],
                    }
                },
                ai_context=ai_context,
            )

        published_asset = artifacts["published_asset_bundle"][0]
        self.assertEqual(
            published_asset["final_copy"], "AI-polished clarinet publishing copy"
        )
        self.assertEqual(published_asset["copy_generation"]["source"], "local-model")
        self.assertEqual(
            published_asset["copy_generation"]["queue_name"], "copywriter-test"
        )

    def test_build_stage_artifacts_stage8_creates_experiment_packages(self):
        profile = agent_runtime.derive_campaign_profile(
            "AI appointment setter for roofing companies with SMS follow-up and lead qualification."
        )
        published_assets = [
            {
                "asset_id": blueprint["asset_id"],
                "platform": blueprint["platform"],
                "headline": blueprint["title"],
                "distribution_location": blueprint["distribution_location"],
                "publish_window": f"Day {index + 1}",
            }
            for index, blueprint in enumerate(agent_runtime.content_asset_blueprints(profile))
        ]
        artifacts = agent_runtime.build_stage_artifacts(
            {"id": "08-analytics-iteration"},
            {"product_brief": profile["brief"]},
            {
                "artifacts": {
                    "monitored_assets": published_assets,
                    "engagement_playbook": [{"asset_id": item["asset_id"]} for item in published_assets],
                }
            },
        )

        self.assertEqual(len(artifacts["experiment_packages"]), 3)
        for experiment in artifacts["experiment_packages"]:
            self.assertGreaterEqual(len(experiment["variants"]), 2)
            for variant in experiment["variants"]:
                self.assertEqual(len(variant["assets"]), len(published_assets))

    def test_claim_queue_slot_prunes_stale_entries(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            queue_root = Path(temp_dir)
            queue_dir = queue_root / "stale-queue"
            pending_dir = queue_dir / "pending"
            active_dir = queue_dir / "active"
            pending_dir.mkdir(parents=True, exist_ok=True)
            active_dir.mkdir(parents=True, exist_ok=True)

            stale_pending = pending_dir / "000-old-pending.json"
            stale_active = active_dir / "000-old-active.json"
            for path in (stale_pending, stale_active):
                path.write_text('{"status":"stale"}', encoding="utf-8")
                old_time = time.time() - 10
                os.utime(path, (old_time, old_time))

            with agent_runtime.claim_queue_slot(
                queue_root=queue_root,
                queue_name="stale-queue",
                max_concurrency=1,
                payload={"actor": "fresh-worker", "role": "worker", "model_name": "test"},
                poll_seconds=0.01,
                timeout_seconds=0.05,
            ) as queue:
                self.assertEqual(queue["queue_name"], "stale-queue")
                self.assertFalse(stale_pending.exists())
                self.assertFalse(stale_active.exists())

    def test_build_stage_artifacts_stage9_creates_ninety_day_scale_plan(self):
        profile = agent_runtime.derive_campaign_profile("custom 3d parts for tools")
        artifacts = agent_runtime.build_stage_artifacts(
            {"id": "09-content-scaling"},
            {"product_brief": profile["brief"]},
            {
                "artifacts": {
                    "analytics_scorecard": [{"asset_id": "linkedin-authority-post", "platform": "LinkedIn"}],
                    "experiment_backlog": ["Reuse winning exact-fit proof angles."],
                    "next_cycle_inputs": ["Promote the best-performing pillars."],
                }
            },
        )

        self.assertEqual(artifacts["scale_strategy"]["duration_days"], 90)
        self.assertEqual(len(artifacts["monthly_themes"]), 3)
        self.assertEqual(len(artifacts["daily_content_schedule"]), 90)
        self.assertEqual(
            len(artifacts["daily_content_schedule"][0]["platform_deliverables"]),
            len(agent_runtime.content_asset_blueprints(profile)),
        )
        self.assertEqual(
            len(artifacts["scaled_asset_bundle"]),
            artifacts["scale_strategy"]["total_planned_assets"],
        )
        self.assertTrue(artifacts["visual_generation_plan"]["enabled"])
        self.assertGreater(len(artifacts["visual_generation_plan"]["batches"]), 0)
        self.assertEqual(
            artifacts["visual_generation_plan"]["summary"]["total_visual_jobs"],
            artifacts["scale_strategy"]["total_planned_assets"],
        )
        self.assertIn(
            "Day 1", artifacts["scaled_asset_bundle"][0]["publish_window"]
        )
        self.assertTrue(artifacts["scaled_asset_bundle"][0]["final_copy"])

    def test_stage9_uses_copywriter_for_each_scaled_asset_when_configured(self):
        profile = agent_runtime.derive_campaign_profile("custom 3d parts for tools")
        ai_context = {
            "settings": {
                "copywriting_enabled": "true",
                "copywriter_model_name": "qwen2.5:7b",
                "copywriter_temperature": "0.7",
                "copywriter_timeout_seconds": "30",
                "copywriter_queue_name": "copywriter-test",
                "copywriter_queue_max_concurrency": "1",
                "queue_poll_seconds": "0.01",
                "queue_timeout_seconds": "5",
                "model_endpoint": "http://localhost:11434",
                "visual_generation_enabled": "true",
                "visual_batch_size": "24",
                "visual_image_variants": "1",
                "visual_video_variants": "1",
            },
            "queue_root": Path(tempfile.mkdtemp()),
            "output_dir": tempfile.mkdtemp(),
        }

        def fake_generate(stage_id, asset, profile, ai_context):
            return {
                **asset,
                "final_copy": f"AI::{asset['asset_id']}",
                "copy_generation": {
                    "source": "local-model",
                    "model_name": "qwen2.5:7b",
                    "queue_name": "copywriter-test",
                    "fallback_reason": "",
                },
            }

        with mock.patch.object(
            agent_runtime,
            "generate_asset_copy",
            side_effect=fake_generate,
        ) as mocked_generate:
            artifacts = agent_runtime.build_stage_artifacts(
                {"id": "09-content-scaling"},
                {"product_brief": profile["brief"]},
                {
                    "artifacts": {
                        "analytics_scorecard": [{"asset_id": "linkedin-authority-post", "platform": "LinkedIn"}],
                        "experiment_backlog": ["Reuse winning exact-fit proof angles."],
                        "next_cycle_inputs": ["Promote the best-performing pillars."],
                    }
                },
                ai_context=ai_context,
            )

        self.assertEqual(
            mocked_generate.call_count,
            artifacts["scale_strategy"]["total_planned_assets"],
        )
        self.assertTrue(
            all(
                asset["copy_generation"]["source"] == "local-model"
                for asset in artifacts["scaled_asset_bundle"]
            )
        )

    def test_process_visual_generation_plan_writes_results(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            plan = {
                "enabled": True,
                "batches": [
                    {
                        "batch_id": "visual-batch-001",
                        "sequence": 1,
                        "job_count": 1,
                        "jobs": [
                            {
                                "asset_id": "linkedin-authority-post-day-001",
                                "asset_type": "image",
                                "publish_window": "Day 1",
                                "platform": "LinkedIn",
                                "prompt": "Create image",
                                "output_filename": "linkedin-authority-post-day-001.png",
                            }
                        ],
                    }
                ],
            }
            settings = {
                "visual_generation_enabled": "true",
                "visual_timeout_seconds": "10",
                "visual_model_endpoint": "http://local-visual-runtime:8188",
                "visual_runtime_type": "comfyui",
            }

            with mock.patch.object(agent_runtime, "visual_runtime_available", return_value=True):
                with mock.patch.object(
                    agent_runtime,
                    "resolve_visual_checkpoint_name",
                    return_value="dreamshaper_8.safetensors",
                ):
                    with mock.patch.object(
                        agent_runtime,
                        "generate_visual_job",
                        return_value={
                            "asset_id": "linkedin-authority-post-day-001",
                            "asset_type": "image",
                            "status": "generated",
                            "output_path": "/tmp/generated.png",
                            "publish_window": "Day 1",
                            "platform": "LinkedIn",
                        },
                    ) as mocked_generate:
                        result = agent_runtime.process_visual_generation_plan(
                            temp_dir,
                            {"product_brief": "fidget spinner"},
                            plan,
                            settings,
                        )

            self.assertTrue(result["runtime_available"])
            self.assertEqual(result["generated_assets"], 1)
            self.assertEqual(
                mocked_generate.call_args.args[3]["visual_checkpoint_name"],
                "dreamshaper_8.safetensors",
            )
            self.assertTrue(
                (
                    Path(result["results_directory"])
                    / "visual-batch-001-results.json"
                ).exists()
            )

    def test_apply_template_placeholders_preserves_native_types_for_exact_tokens(self):
        rendered = agent_runtime.apply_template_placeholders(
            {
                "seed": "{{SEED}}",
                "cfg": "{{CFG}}",
                "prompt": "Prompt: {{PROMPT}}",
            },
            {
                "SEED": 123456,
                "CFG": 3.5,
                "PROMPT": "Use a product close-up",
            },
        )

        self.assertEqual(rendered["seed"], 123456)
        self.assertEqual(rendered["cfg"], 3.5)
        self.assertEqual(rendered["prompt"], "Prompt: Use a product close-up")

    def test_visual_job_settings_supports_separate_image_and_video_backends(self):
        settings = {
            "visual_runtime_type": "comfyui",
            "visual_model_endpoint": "http://legacy-visual-runtime:8188",
            "visual_image_runtime_type": "comfyui",
            "visual_image_model_endpoint": "http://image-runtime:8188",
            "visual_image_workflow_path": "/configs/workflows/flux-klein-image-workflow.json",
            "visual_image_model_name": "Flux2-Klein-9B-KV-Q5_0.gguf",
            "visual_image_checkpoint_name": "Flux2-Klein-9B-KV-Q5_0.gguf",
            "visual_video_runtime_type": "comfyui",
            "visual_video_model_endpoint": "http://video-runtime:8188",
            "visual_video_workflow_path": "/configs/workflows/ltx-distilled-video-workflow.json",
            "visual_video_model_name": "ltxv-2b",
            "visual_video_frame_rate": "25",
        }

        image_settings = agent_runtime.visual_job_settings(settings, "image")
        video_settings = agent_runtime.visual_job_settings(settings, "video")

        self.assertEqual(image_settings["visual_model_endpoint"], "http://image-runtime:8188")
        self.assertEqual(
            image_settings["visual_checkpoint_name"],
            "Flux2-Klein-9B-KV-Q5_0.gguf",
        )
        self.assertEqual(
            video_settings["visual_model_endpoint"],
            "http://video-runtime:8188",
        )
        self.assertEqual(video_settings["visual_model_name"], "ltxv-2b")
        self.assertEqual(
            video_settings["visual_workflow_name"],
            "ltx-distilled-video-workflow",
        )
        self.assertEqual(video_settings["visual_generation_mode"], "ltx-native-video")

    def test_generate_visual_job_uses_native_video_output_when_available(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            settings = {
                "visual_runtime_type": "comfyui",
                "visual_model_endpoint": "http://video-runtime:8188",
                "visual_timeout_seconds": "10",
                "visual_video_duration_seconds": "15",
                "visual_negative_prompt": "blur",
                "visual_steps": "20",
                "visual_cfg": "7.0",
                "visual_sampler_name": "euler",
                "visual_scheduler": "normal",
                "visual_width": "768",
                "visual_height": "768",
                "visual_generation_mode": "ltx-native-video",
                "visual_workflow_name": "ltx-distilled-video-workflow",
                "visual_model_name": "ltxv-2b-0.9.8-distilled.safetensors",
                "visual_source_suffix": "-ltx-native-source",
            }
            job = {
                "asset_id": "short-video-script-day-001",
                "asset_type": "video",
                "prompt": "Create a plumbing automation explainer clip",
                "output_filename": "short-video-script-day-001.mp4",
                "publish_window": "Day 1",
                "platform": "Short-form video channels",
            }

            with mock.patch.object(
                agent_runtime,
                "build_visual_job_prompt_graph",
                return_value={"workflow": "ltx"},
            ):
                with mock.patch.object(
                    agent_runtime,
                    "read_json_response",
                    side_effect=[
                        {"prompt_id": "abc123"},
                        {
                            "abc123": {
                                "outputs": {
                                    "9": {
                                        "videos": [
                                            {
                                                "filename": "ltx-output.mp4",
                                                "subfolder": "campaign/day-1",
                                                "type": "output",
                                            }
                                        ]
                                    }
                                }
                            }
                        },
                    ],
                ):
                    with mock.patch.object(
                        agent_runtime,
                        "download_comfyui_output_ref",
                        return_value=b"fake-mp4",
                    ):
                        with mock.patch.object(
                            agent_runtime,
                            "normalize_generated_video",
                        ) as mocked_normalize:
                            result = agent_runtime.generate_visual_job(
                                temp_dir,
                                "picoclaw",
                                job,
                                settings,
                            )

            self.assertEqual(result["status"], "generated")
            self.assertEqual(result["generation_mode"], "ltx-native-video")
            self.assertEqual(result["workflow_name"], "ltx-distilled-video-workflow")
            self.assertTrue(result["source_video_path"].endswith("-ltx-native-source.mp4"))
            mocked_normalize.assert_called_once()

    def test_resolve_visual_checkpoint_name_prefers_available_configured_checkpoint(self):
        settings = {
            "visual_model_endpoint": "http://local-visual-runtime:8188",
            "visual_timeout_seconds": "10",
            "visual_checkpoint_name": "dreamshaper_8.safetensors",
        }

        with mock.patch.object(
            agent_runtime,
            "available_visual_checkpoints",
            return_value=["dreamshaper_8.safetensors", "AOM2-Hard.safetensors"],
        ):
            self.assertEqual(
                agent_runtime.resolve_visual_checkpoint_name(settings),
                "dreamshaper_8.safetensors",
            )

    def test_resolve_visual_checkpoint_name_falls_back_when_configured_checkpoint_missing(self):
        settings = {
            "visual_model_endpoint": "http://local-visual-runtime:8188",
            "visual_timeout_seconds": "10",
            "visual_checkpoint_name": "v1-5-pruned-emaonly.ckpt",
        }

        with mock.patch.object(
            agent_runtime,
            "available_visual_checkpoints",
            return_value=["AOM2-Hard.safetensors", "dreamshaper_8.safetensors"],
        ):
            self.assertEqual(
                agent_runtime.resolve_visual_checkpoint_name(settings),
                "dreamshaper_8.safetensors",
            )

    def test_resolve_visual_checkpoint_name_uses_first_available_when_no_preferred_fallback_exists(self):
        settings = {
            "visual_model_endpoint": "http://local-visual-runtime:8188",
            "visual_timeout_seconds": "10",
            "visual_checkpoint_name": "missing.ckpt",
        }

        with mock.patch.object(
            agent_runtime,
            "available_visual_checkpoints",
            return_value=["custom-model.safetensors", "other-model.safetensors"],
        ):
            self.assertEqual(
                agent_runtime.resolve_visual_checkpoint_name(settings),
                "custom-model.safetensors",
            )

    def test_write_experiment_outputs_truncates_long_campaign_slug(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            long_brief = "zumiez " + ("streetwear snowboard skate accessories " * 20)
            experiment_output = agent_runtime.write_experiment_outputs(
                temp_dir,
                {"product_brief": long_brief},
                [
                    {
                        "experiment_id": "01-hook-angle-test",
                        "name": "Hook angle test",
                        "hypothesis": "test",
                        "variants": [{"variant_id": "a", "assets": [{"asset_id": "x"}]}],
                    }
                ],
            )

            written = Path(experiment_output["files"][0])
            self.assertTrue(written.exists())
            self.assertLessEqual(len(written.name), 120)

    def test_write_experiment_outputs_and_bundle(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            for rel in [
                "intake/current-brief.json",
                "reports/06-publishing-distribution-manager-report.json",
                "handoffs/06-publishing-distribution-handoff.json",
                "handoffs/08-analytics-iteration-handoff.json",
                "handoffs/09-content-scaling-handoff.json",
                "approvals/08-analytics-iteration-approval.json",
                "outbound/social/social.txt",
            ]:
                path = base / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}", encoding="utf-8")

            (base / "handoffs" / "06-publishing-distribution-handoff.json").write_text(
                json.dumps(
                    {
                        "artifacts": {
                            "published_asset_bundle": [
                                {
                                    "asset_id": "linkedin-authority-post",
                                    "platform": "LinkedIn",
                                    "headline": "LinkedIn authority post",
                                    "distribution_location": "LinkedIn company page",
                                    "publish_window": "Day 1",
                                    "final_copy": "LinkedIn base copy",
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            (base / "handoffs" / "08-analytics-iteration-handoff.json").write_text(
                json.dumps(
                    {
                        "artifacts": {
                            "experiment_packages": [
                                {
                                    "experiment_id": "01-hook-angle-test",
                                    "name": "Hook angle test",
                                    "variants": [
                                        {
                                            "variant_id": "pain-point-led",
                                            "label": "Pain-point led",
                                            "assets": [
                                                {
                                                    "asset_id": "linkedin-authority-post",
                                                    "platform": "LinkedIn",
                                                    "headline": "LinkedIn authority post",
                                                    "distribution_location": "LinkedIn company page",
                                                    "publish_window": "Day 1",
                                                    "variant_copy": "Variant copy",
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            (base / "handoffs" / "09-content-scaling-handoff.json").write_text(
                json.dumps(
                    {
                        "active_campaign": {"product_brief": "fidget spinner"},
                        "artifacts": {
                            "scaled_asset_bundle": [
                                {
                                    "asset_id": "linkedin-authority-post-day-001",
                                    "platform": "LinkedIn",
                                    "headline": "Day 1: LinkedIn scaling copy",
                                    "distribution_location": "LinkedIn company page",
                                    "publish_window": "Day 1",
                                    "theme": "Exact-fit replacement education",
                                    "message_pillar": "Exact-fit replacements",
                                    "proof_points": ["Custom-fit parts for niche tools"],
                                    "objection_to_address": "Will the part fit?",
                                    "final_copy": "Scaled LinkedIn copy",
                                }
                            ],
                            "visual_generation_plan": {
                                "enabled": True,
                                "batch_size": 24,
                                "summary": {
                                    "total_visual_jobs": 1,
                                    "image_jobs": 1,
                                    "video_jobs": 0,
                                },
                                "batches": [
                                    {
                                        "batch_id": "visual-batch-001",
                                        "sequence": 1,
                                        "job_count": 1,
                                        "job_types": ["image"],
                                        "jobs": [
                                            {
                                                "asset_id": "linkedin-authority-post-day-001",
                                                "platform": "LinkedIn",
                                                "publish_window": "Day 1",
                                                "asset_type": "image",
                                                "variant_count": 1,
                                                "prompt": "Create image",
                                                "output_filename": "linkedin-authority-post-day-001.png",
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            generated_visual = (
                base
                / "outbound"
                / "visual-content"
                / "generated"
                / "fidget-spinner"
                / "day-1"
                / "linkedin-authority-post-day-001.png"
            )
            generated_visual.parent.mkdir(parents=True, exist_ok=True)
            generated_visual.write_bytes(b"fakepng")

            experiment_output = agent_runtime.write_experiment_outputs(
                temp_dir,
                {"product_brief": "fidget spinner"},
                [
                    {
                        "experiment_id": "01-hook-angle-test",
                        "name": "Hook angle test",
                        "hypothesis": "test",
                        "variants": [
                            {"variant_id": "a", "assets": [{"asset_id": "x"}]},
                            {"variant_id": "b", "assets": [{"asset_id": "x"}]},
                        ],
                    }
                ],
            )
            bundle = agent_runtime.create_campaign_bundle(
                temp_dir,
                {"product_brief": "fidget spinner", "source": "telegram"},
                experiment_output,
            )

            self.assertEqual(len(experiment_output["files"]), 1)
            self.assertTrue(Path(bundle["bundle_directory"]).exists())
            self.assertTrue(Path(bundle["zip_path"]).exists())
            self.assertTrue(Path(bundle["media_package_directory"]).exists())
            self.assertTrue(Path(bundle["media_package_zip_path"]).exists())
            self.assertEqual(bundle["media_file_count"], 1)
            self.assertTrue(
                (
                    Path(bundle["bundle_directory"])
                    / "platform-content"
                    / "base"
                    / "linkedin-linkedin-authority-post.txt"
                ).exists()
            )
            self.assertTrue(
                (
                    Path(bundle["bundle_directory"])
                    / "platform-content"
                    / "experiments"
                    / "01-hook-angle-test"
                    / "pain-point-led"
                    / "linkedin-linkedin-authority-post.txt"
                ).exists()
            )
            self.assertTrue(
                (
                    Path(bundle["bundle_directory"])
                    / "platform-content"
                    / "scaled"
                    / "day-1"
                    / "linkedin-linkedin-authority-post-day-001.txt"
                ).exists()
            )
            self.assertTrue(
                (
                    Path(bundle["bundle_directory"])
                    / "visual-content"
                    / "batches"
                    / "visual-batch-001.json"
                ).exists()
            )
            self.assertTrue(
                (
                    Path(bundle["bundle_directory"])
                    / "media"
                    / "day-1"
                    / "linkedin-authority-post-day-001.png"
                ).exists()
            )
            bundle_manifest = json.loads(
                (Path(bundle["bundle_directory"]) / "bundle-manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(bundle_manifest["media_package"]["file_count"], 1)
            with zipfile.ZipFile(bundle["media_package_zip_path"]) as archive:
                self.assertIn("day-1/linkedin-authority-post-day-001.png", archive.namelist())


if __name__ == "__main__":
    unittest.main()
