"""Cheap tests for GitHub-only replay, without Make tokens or video generation."""
import json
import tempfile
from pathlib import Path
import unittest

from scripts.preflight_payload import prepare
from scripts.validate_festival_timing import validate as validate_festival_timing


def decode_cached_episode(payload):
    """Decode the cached episode whether it was serialized once or nested as JSON text."""
    for _ in range(3):
        if isinstance(payload, dict):
            return payload
        if not isinstance(payload, str):
            break
        payload = json.loads(payload)
    raise ValueError(
        "Cached episode payload must decode to a JSON object; "
        f"got {type(payload).__name__}"
    )


def story():
    return {
        "long_video": {"scenes": [{"text": "यह हमारे पुराने मंदिर की कथा है"}]},
        "shorts": {"scenes": [{"text": "सवाल यही है"}]},
        "seo_metadata": {
            "long_video_title": "रहस्यमयी मंदिर की नई कथा",
            "shorts_title": "क्या है इस मंदिर का सच?"
        },
        "correlationId": "verified-10214",
    }


class PreflightPayloadTests(unittest.TestCase):
    def test_workflow_calls_preflight_as_module(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github" /
                    "workflows" / "render.yml").read_text(encoding="utf-8")
        self.assertIn("run: python -m scripts.preflight_payload", workflow)
        self.assertNotIn("run: python scripts/preflight_payload.py", workflow)

    def test_three_minute_policy_is_scoped_to_visual_director_test_pipeline(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github" /
                    "workflows" / "render.yml").read_text(encoding="utf-8")
        self.assertIn('if [[ "$PIPELINE" == "visual-director-v2-oflifepart31" ]]', workflow)
        self.assertIn("export LONG_MIN_TARGET_MINUTES=2.25", workflow)
        self.assertIn("export LONG_MAX_TARGET_MINUTES=4", workflow)
        self.assertIn("export LOCK_REQUESTED_DURATION=true", workflow)
        self.assertIn("export LOCK_REQUESTED_DURATION=false", workflow)

    def test_manual_story_file_option_replaces_large_payload_paste(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github" /
                    "workflows" / "render.yml").read_text(encoding="utf-8")
        self.assertIn("      story_file:", workflow)
        self.assertIn("STORY_FILE: ${{ inputs.story_file || '' }}", workflow)
        self.assertIn("inputs.story_file != ''", workflow)

    def test_short_at_filename_reference_works_in_legacy_payload_field(self):
        result = prepare({
            "NEW_DISPATCH_PAYLOAD": "@vijayadashami_2026_10_20_review.json",
            "NEW_PIPELINE": "visual-director-v2-oflifepart31",
            "PUBLICATION_DATE_IST": "2026-10-20",
            "REVIEW_APPROVED": "false",
        })
        episode = json.loads(result["payload"])
        self.assertEqual(episode["seo_metadata"]["shorts_title"],
                         "दशहरे पर शस्त्र पूजा की अनदेखी परंपरा")
        self.assertTrue(result["festival_date_check"]["ok"])

    def test_short_at_filename_reference_never_bypasses_path_safety(self):
        with self.assertRaisesRegex(ValueError, "story_file must be"):
            prepare({"NEW_DISPATCH_PAYLOAD": "@../../secrets.json",
                     "NEW_PIPELINE": "visual-director-v2-oflifepart31"})

    def test_october_review_story_replays_without_make_credits(self):
        checked = prepare({
            "STORY_FILE": "vijayadashami_2026_10_20_review.json",
            "NEW_PIPELINE": "visual-director-v2-oflifepart31",
            "PUBLICATION_DATE_IST": "2026-10-20",
            "REVIEW_APPROVED": "false",
        })
        episode = json.loads(checked["payload"])
        self.assertEqual(len(episode["long_video"]["scenes"]), 6)
        self.assertEqual(len(episode["shorts"]["scenes"]), 5)
        self.assertTrue(checked["festival_date_check"]["ok"])
        second_date_gate = validate_festival_timing(episode, publish_date="2026-10-20")
        self.assertTrue(second_date_gate["ok"], second_date_gate["issues"])
        self.assertEqual(checked["pipeline"], "visual-director-v2-oflifepart31")
        self.assertFalse(checked["source_run_id"])

    def test_cached_episode_decoder_accepts_nested_json_text(self):
        encoded = json.dumps(json.dumps(story(), ensure_ascii=False), ensure_ascii=False)
        self.assertEqual(decode_cached_episode(encoded)["correlationId"], "verified-10214")

    def test_saved_story_has_no_blocking_hindi_or_packaging_issues(self):
        """Validate the story actually cached by the current preflight run."""
        replay = Path("out/replay_inputs.json")
        if not replay.exists():
            self.skipTest("requires the current preflight cached story")
        checked = json.loads(replay.read_text(encoding="utf-8"))
        story_payload = decode_cached_episode(checked["payload"])
        from content_qc import validate_payload
        from spoken_hindi_qc import assess_scenes
        packaging = validate_payload(story_payload)
        self.assertTrue(packaging["ok"], packaging)
        # Packaging metadata warnings are advisory and must not block a production render.
        # Keep the test focused on actual blocking issues plus spoken-Hindi safety.
        with tempfile.TemporaryDirectory() as tmp:
            narration = assess_scenes(
                story_payload["long_video"]["scenes"], story_payload["shorts"]["scenes"],
                report_path=Path(tmp) / "spoken_hindi_test.json",
            )
        self.assertIn(narration["status"], ("clear", "review"))
        self.assertEqual(narration["severeScenes"], 0)

    def test_failed_run_191_original_stays_blocked_but_corrected_replay_passes_both_date_gates(self):
        with self.assertRaisesRegex(ValueError, "Festival-date preflight BLOCKED"):
            prepare({
                "STORY_FILE": "vijayadashami_2026_10_20_run191_original.json",
                "NEW_PIPELINE": "visual-director-v2-oflifepart31",
                "PUBLICATION_DATE_IST": "2026-10-20",
                "REVIEW_APPROVED": "false",
            })
        verified = prepare({
            "STORY_FILE": "vijayadashami_2026_10_20_run191_review.json",
            "NEW_PIPELINE": "visual-director-v2-oflifepart31",
            "PUBLICATION_DATE_IST": "2026-10-20",
            "REVIEW_APPROVED": "false",
        })
        story_payload = json.loads(verified["payload"])
        self.assertEqual((len(story_payload["long_video"]["scenes"]), len(story_payload["shorts"]["scenes"])), (6, 5))
        self.assertTrue(verified["festival_date_check"]["ok"])
        second = validate_festival_timing(story_payload, publish_date="2026-10-20")
        self.assertTrue(second["ok"], second["issues"])

    def test_original_historical_fixture_is_blocked_when_its_date_claim_is_contradictory(self):
        """The original historical fixture must remain blocked by the festival-date gate."""
        with self.assertRaisesRegex(ValueError, "Festival-date preflight BLOCKED"):
            prepare({
                "STORY_FILE": "vijayadashami_2026_10_20_original.json",
                "NEW_PIPELINE": "visual-director-v2-oflifepart31",
                "PUBLICATION_DATE_IST": "2026-10-20",
                "REVIEW_APPROVED": "false",
            })

    def test_story_file_input_cannot_escape_repository_folder(self):
        for filename in ("../../.git/config", "../secrets.json", "/tmp/test.json", "bad.json/"):
            with self.subTest(filename=filename):
                with self.assertRaisesRegex(ValueError, "story_file must be"):
                    prepare({"STORY_FILE": filename, "NEW_PIPELINE": "visual-director-v2-oflifepart31"})

    def test_story_file_input_never_automatically_publishes(self):
        with self.assertRaisesRegex(ValueError, "review-only"):
            prepare({
                "STORY_FILE": "vijayadashami_2026_10_20_review.json",
                "REVIEW_APPROVED": "true",
                "NEW_PIPELINE": "visual-director-v2-oflifepart31",
            })

    def test_truncated_payload_reports_recovery_hint(self):
        with self.assertRaisesRegex(ValueError, "story_file"):
            prepare({
                "NEW_DISPATCH_PAYLOAD": '{"seo":{"thumbnailText":"' + "x" * 1000,
                "NEW_PIPELINE": "visual-director-v2-oflifepart31",
            })

    def test_raw_make_story_is_cached(self):
        src = json.dumps(story(), ensure_ascii=False)
        x = prepare({"NEW_DISPATCH_PAYLOAD": src, "NEW_PIPELINE": "visual-director-v2-oflifepart31"})
        self.assertEqual(json.loads(x["payload"])["correlationId"], "verified-10214")
        self.assertEqual(x["pipeline"], "visual-director-v2-oflifepart31")
        self.assertEqual(len(x["payload_sha256"]), 64)

    def test_make_github_dispatch_envelope_preserves_scope(self):
        envelope = {"ref":"visual-director-v2", "inputs": {
            "payload":json.dumps(story(), ensure_ascii=False),
            "pipeline":"visual-director-v2-oflifepart31",
            "qc_verdict":"PASS",
        }}
        x = prepare({"NEW_DISPATCH_PAYLOAD":json.dumps(envelope,ensure_ascii=False),
                     "NEW_PIPELINE":"canva-updated-flow"})
        self.assertEqual(x["pipeline"], "visual-director-v2-oflifepart31")

    def test_replay_uses_same_script_and_hash(self):
        first = prepare({"NEW_DISPATCH_PAYLOAD":json.dumps(story(),ensure_ascii=False),
                         "NEW_PIPELINE":"visual-director-v2-oflifepart31"})
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "replay_inputs.json"
            p.write_text(json.dumps(first), encoding="utf-8")
            x = prepare({"REPLAY_RUN_ID":"38494884403","REVIEW_APPROVED":"false"},replay_path=p)
            self.assertEqual(first["payload_sha256"], x["payload_sha256"])
            self.assertEqual(first["payload"], x["payload"])

    def test_replay_cannot_be_automatically_published(self):
        with self.assertRaises(ValueError):
            prepare({"REPLAY_RUN_ID":"38494884403","REVIEW_APPROVED":"true"})

    def test_missing_scenes_and_no_payload_fails(self):
        with self.assertRaises(ValueError):
            prepare({"NEW_DISPATCH_PAYLOAD":"{}","NEW_PIPELINE":"visual-director-v2-oflifepart31"})
        with self.assertRaises(ValueError):
            prepare({"REPLAY_RUN_ID":"38494884403","REVIEW_APPROVED":"false"},
                    replay_path="nonexistent-story-file.json")


if __name__=="__main__":
    unittest.main()
