"""Regression tests for the 6–10-minute Long and standalone Short contract."""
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

    def test_infers_runtime_but_rejects_below_six_minutes_even_at_slowest_pace(self):
        payload = _payload([80] * 6)
        payload["_meta"].pop("target_duration_minutes")
        report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertEqual(report["durationMode"], "outside_6_to_10_minute_window")
        self.assertTrue(any(issue.startswith("long_form_runtime_outside_6_to_10_minutes:") for issue in report["issues"]), report["issues"])

    def test_adapts_declared_duration_to_actual_words_when_six_to_ten_minutes(self):
        payload = _payload([108] * 6)
        payload["_meta"]["target_duration_minutes"] = 7.5
        report = validate_payload(payload)
        self.assertTrue(report["ok"], report["issues"])
        self.assertEqual(report["longNarrationWords"], 648)
        self.assertEqual(report["wordsPerMinute"], 100)
        self.assertEqual(report["requestedLongMinutes"], 6.5)
        self.assertEqual(report["durationMode"], "adapted_to_actual_narration")
        self.assertIn("target_duration_adapted_to_actual_narration", report["warnings"])

    def test_rejects_narration_that_is_too_short_even_at_slowest_pace(self):
        payload = _payload([40] * 6)
        payload["_meta"].pop("target_duration_minutes")
        report = validate_payload(payload)
        self.assertFalse(report["ok"])
        self.assertTrue(any(issue.startswith("long_form_runtime_outside_6_to_10_minutes:") for issue in report["issues"]), report["issues"])

    def test_adapts_long_narration_to_maximum_natural_pace(self):
        payload = _payload([201] * 6)
        payload["_meta"]["target_duration_minutes"] = 8
        report = validate_payload(payload)
        self.assertTrue(report["ok"], report["issues"])
        self.assertEqual(report["longNarrationWords"], 1206)
        self.assertEqual(report["wordsPerMinute"], 160)
        self.assertEqual(report["durationMode"], "adapted_to_actual_narration")

    def test_rejects_invalid_content_role(self):
        report = validate_payload(_payload([130] * 6, content_role="LONGFORM_HERO"))
        self.assertFalse(report["ok"])
        self.assertIn("missing_or_invalid_content_role", report["issues"])

    def test_rejects_short_outside_70_to_110_words(self):
        report = validate_payload(_payload([130] * 6, short_counts=[10] * 5))
        self.assertFalse(report["ok"])
        self.assertTrue(any("short_narration_outside_70_110_words" in x for x in report["issues"]))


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
