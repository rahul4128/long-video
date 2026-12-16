"""Regression tests for production 6–10-minute and scoped 3-minute Long contracts."""
import os
import unittest
from unittest.mock import patch

from content_qc import validate_payload


def _scene_text(count, marker):
    return " ".join([f"कथा{marker}"] * count)


def _payload(long_counts, short_counts=None, content_role="retention"):
    short_counts = short_counts or [18, 18, 18, 18, 18]
    return {
        "long_video": {
            "scenes": [
                {"text": _scene_text(count, index)}
                for index, count in enumerate(long_counts, start=1)
            ]
        },
        "shorts": {
            "scenes": [
                {"text": _scene_text(count, index)}
                for index, count in enumerate(short_counts, start=1)
            ]
        },
        "seo_metadata": {
            "long_video_title": "अभिमन्यु की चक्रव्यूह कथा",
            "long_video_description": "महाभारत की कथा",
            "tags": ["महाभारत"],
            "hashtags": ["#महाभारत"],
            "instagram_caption": "Abhimanyu enters the Chakravyuh, facing a battle that tests his courage and resolve. What would you have done in his place? #Abhimanyu #Mahabharat #Chakravyuh",
            "instagram_long_caption": "Explore the full Abhimanyu Chakravyuh story from the Mahabharata, including the difficult decision, the battle, and the meaning of his courage. Which moment stands out to you? #Abhimanyu #Mahabharat #IndianMythology",
        },
        "thumbnail": {"thumbnailText": "अकेला अभिमन्यु"},
        "_meta": {
            "content_role": content_role,
            "entertainment_angle": "नैतिक संघर्ष",
            "fun_with_fact_angle": "महाभारत प्रसंग",
            "experiment_hypothesis": "कथा आधारित प्रस्तुति",
            "next_episode_angle": "अगला प्रसंग",
            "retention_adaptation": "हर दृश्य में नया मोड़",
            "experiment_id": "test_episode_01",
            "shorts_funnel_hook": "अभिमन्यु का निर्णय",
            "long_video_continuation": "पूरी कथा देखें",
            "festival_priority": "low",
            "target_duration_minutes": 8,
            "narration_pacing": {"words_per_minute": 130},
        },
    }


class LongAndShortContentQCTests(unittest.TestCase):
    def test_accepts_six_scenes_and_adaptive_eight_minute_script(self):
        report = validate_payload(_payload([180] * 6))
        self.assertTrue(report["ok"], report["issues"])
        self.assertEqual(report["longNarrationWords"], 1080)
        self.assertEqual(report["shortNarrationWords"], 90)
        self.assertEqual(report["targetLongMinutes"], [6.8, 9.2])
        self.assertEqual(report["targetLongSeconds"], [408, 552])

    def test_infers_runtime_and_rejects_only_when_policy_cannot_fit(self):
        payload = _payload([80] * 6)
        payload["_meta"].pop("target_duration_minutes")
        report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertTrue(any(issue.startswith("long_narration_cannot_fit_configured_runtime_and_voice_range:480:") for issue in report["issues"]), report["issues"])

    def test_locked_runtime_rejects_silent_duration_adaptation(self):
        payload = _payload([788, 0, 0, 0, 0, 0])
        payload["_meta"]["target_duration_minutes"] = 7.5
        payload["_meta"]["narration_pacing"]["words_per_minute"] = 130
        with patch.dict(os.environ, {"LOCK_REQUESTED_DURATION": "true"}):
            report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertEqual(report["requestedLongMinutes"], 7.5)
        self.assertEqual(report["durationMode"], "declared")
        self.assertTrue(any("long_narration_cannot_fit_locked_runtime" in issue for issue in report["issues"]))

    def test_adapts_shorter_complete_script_to_natural_minimum_pace_and_runtime(self):
        # Regression for the Dec 14 Make payload: 808 words cannot fit 7.5m
        # at 110–160 WPM, but can truthfully fit 7.35m at 110 WPM.
        payload = _payload([135, 135, 135, 135, 134, 134])
        payload["_meta"]["target_duration_minutes"] = 7.5
        payload["_meta"]["narration_pacing"]["words_per_minute"] = 130
        with patch.dict(os.environ, {"LOCK_REQUESTED_DURATION": "false"}):
            report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertEqual(report["longNarrationWords"], 808)
        self.assertEqual(report["wordsPerMinute"], 110)
        self.assertEqual(report["requestedLongMinutes"], 7.35)
        self.assertEqual(report["durationMode"], "adapted_target_duration")
        self.assertEqual(report["absoluteMinimumLongWords"], 960)
        self.assertTrue(any("long_narration_below_absolute_runtime_word_floor:808:minimum_960" in issue for issue in report["issues"]), report["issues"])

    def test_rejects_script_that_cannot_fit_declared_runtime_at_natural_voice_pace(self):
        payload = _payload([108] * 6)
        payload["_meta"]["target_duration_minutes"] = 7.5
        report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertEqual(report["longNarrationWords"], 648)
        self.assertTrue(any("long_narration_cannot_fit_configured_runtime_and_voice_range" in issue for issue in report["issues"]))

    def test_rejects_short_script_even_when_declared_wpm_would_fit(self):
        payload = _payload([120] * 6)
        payload["_meta"]["target_duration_minutes"] = 6
        payload["_meta"]["narration_pacing"]["words_per_minute"] = 120
        report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertEqual(report["longNarrationWords"], 720)
        self.assertEqual(report["absoluteMinimumLongWords"], 960)
        self.assertTrue(any("long_narration_below_absolute_runtime_word_floor:720:minimum_960" in issue for issue in report["issues"]), report["issues"])

    def test_visual_director_three_minute_policy_accepts_360_to_430_words(self):
        policy = {
            "LONG_MIN_TARGET_MINUTES": "2.25",
            "LONG_MAX_TARGET_MINUTES": "4",
            "LONG_MIN_WPM": "110",
            "LONG_MAX_WPM": "160",
            "LONG_DEFAULT_WPM": "130",
            "LOCK_REQUESTED_DURATION": "true",
        }
        for counts, expected_wpm, expected_words in (
            ([60] * 6, 120, 360),
            ([72, 72, 72, 72, 71, 71], 143, 430),
        ):
            with self.subTest(expected_words=expected_words), patch.dict(os.environ, policy):
                payload = _payload(counts)
                payload["_meta"]["target_duration_minutes"] = 3
                report = validate_payload(payload)
            self.assertTrue(report["ok"], report["issues"])
            self.assertEqual(report["longNarrationWords"], expected_words)
            self.assertEqual(report["requestedLongMinutes"], 3)
            self.assertEqual(report["wordsPerMinute"], expected_wpm)
            self.assertEqual(report["absoluteMinimumLongWords"], 360)

    def test_visual_director_three_minute_policy_rejects_below_360_word_floor(self):
        policy = {
            "LONG_MIN_TARGET_MINUTES": "2.25",
            "LONG_MAX_TARGET_MINUTES": "4",
            "LONG_MIN_WPM": "110",
            "LONG_MAX_WPM": "160",
            "LONG_DEFAULT_WPM": "130",
            "LOCK_REQUESTED_DURATION": "true",
        }
        with patch.dict(os.environ, policy):
            payload = _payload([60, 60, 60, 60, 60, 59])
            payload["_meta"]["target_duration_minutes"] = 3
            report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertEqual(report["longNarrationWords"], 359)
        self.assertEqual(report["absoluteMinimumLongWords"], 360)
        self.assertTrue(any(
            issue.startswith("long_narration_below_absolute_runtime_word_floor:359:minimum_360")
            for issue in report["issues"]
        ), report["issues"])

    def test_adapts_voice_pace_to_actual_narration(self):
        payload = _payload([200] * 6)
        payload["_meta"]["target_duration_minutes"] = 8
        report = validate_payload(payload)
        self.assertTrue(report["ok"], report["issues"])
        self.assertEqual(report["longNarrationWords"], 1200)
        self.assertEqual(report["wordsPerMinute"], 150)
        self.assertEqual(report["durationMode"], "adapted_voice_pace")

    def test_rejects_invalid_content_role(self):
        report = validate_payload(_payload([130] * 6, content_role="LONGFORM_HERO"))
        self.assertFalse(report["ok"])
        self.assertIn("missing_or_invalid_content_role", report["issues"])

    def test_rejects_short_outside_70_to_110_words(self):
        report = validate_payload(_payload([130] * 6, short_counts=[10] * 5))
        self.assertFalse(report["ok"])
        self.assertTrue(any("short_narration_outside_70_110_words" in x for x in report["issues"]))

    def test_rejects_platform_specific_cta_in_reusable_short(self):
        payload = _payload([130] * 6)
        payload["shorts"]["scenes"][-1]["text"] = "ऐसी और कहानियों के लिए जुड़े रहें। सब्सक्राइब करें।"
        report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertIn("platform_specific_cta_in_reusable_short", report["issues"])


    def test_production_requires_independent_qa_pass(self):
        payload = _payload([180] * 6)
        payload["_meta"]["independent_qa_decision"] = "REJECT"
        with patch.dict(os.environ, {"REQUIRE_INDEPENDENT_QA": "true"}):
            report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertIn("independent_qa_not_pass:REJECT", report["issues"])

    def test_production_rejects_missing_independent_qa(self):
        payload = _payload([180] * 6)
        with patch.dict(os.environ, {"REQUIRE_INDEPENDENT_QA": "true"}):
            report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertIn("independent_qa_not_pass:MISSING", report["issues"])

    def test_normalizes_missing_episode_hashtags_before_media_gate(self):
        from content_qc import normalize_episode_social_metadata
        payload = _payload([180] * 6)
        payload["_meta"]["experiment_id"] = "mahabharat_karna_dharma_dilemma_20261215"
        payload["seo_metadata"]["instagram_caption"] = (
            "Karna's difficult choice reveals the conflict between loyalty and truth. "
            "What would you have chosen?"
        )
        payload["seo_metadata"]["instagram_long_caption"] = (
            "Explore Karna's moral dilemma in the Mahabharata, from the truth of his birth "
            "to his loyalty to Duryodhana. Share your perspective."
        )
        payload["seo_metadata"]["secondaryKeywords"] = [
            "कर्ण और दुर्योधन", "महाभारत के रहस्य", "कर्ण का सच", "धर्म और निष्ठा"
        ]
        changes = normalize_episode_social_metadata(payload)
        seo = payload["seo_metadata"]
        self.assertIn("instagram_short_hashtags", changes)
        self.assertIn("instagram_long_hashtags", changes)
        self.assertGreaterEqual(len(__import__("re").findall(r"#[A-Za-z0-9_]+", seo["instagram_caption"])), 3)
        self.assertGreaterEqual(len(__import__("re").findall(r"#[A-Za-z0-9_]+", seo["instagram_long_caption"])), 3)
        self.assertGreaterEqual(len(seo["secondaryKeywords"]), 5)
        report = validate_payload(payload)
        self.assertFalse(any("instagram_" in issue for issue in report["issues"]), report["issues"])

    def test_rejects_missing_instagram_seo_captions(self):
        payload = _payload([130] * 6)
        payload["seo_metadata"].pop("instagram_caption")
        payload["seo_metadata"].pop("instagram_long_caption")
        report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertIn("instagram_short_caption_missing_or_too_short", report["issues"])
        self.assertIn("instagram_long_caption_missing_or_too_short", report["issues"])

    def test_rejects_hindi_instagram_caption_when_english_is_required(self):
        payload = _payload([130] * 6)
        payload["seo_metadata"]["instagram_caption"] = "अभिमन्यु की कहानी #Abhimanyu #Mahabharat #Chakravyuh"
        report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertIn("instagram_short_caption_must_be_english", report["issues"])

    def test_rejects_wrong_scene_counts(self):
        report = validate_payload(_payload([156] * 5))
        self.assertFalse(report["ok"])
        self.assertTrue(any("long_scene_count_must_be_6" in x for x in report["issues"]))


if __name__ == "__main__":
    unittest.main()
