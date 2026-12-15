"""Offline tests for recovery input gates; these tests never call Gemini."""
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from recover_long_narration import validate_recovery_inputs


def valid_inputs():
    payload = {
        "long_video": {
            "scenes": [{"text": ("कथा और धर्म का यह महत्वपूर्ण संदेश जीवन में कर्तव्य और धैर्य सिखाता है। " * 15)} for _ in range(6)]
        }
    }
    props = {"scenes": [{"durationInSeconds": 60} for _ in range(6)]}
    return payload, props


class RecoveryPreflightTests(unittest.TestCase):
    def test_pilot_runtime_projection_returns_wide_estimate(self):
        from recover_long_narration import estimate_runtime_window
        window = estimate_runtime_window(90, 180, 1080)
        self.assertAlmostEqual(window["projected_seconds"], 540)
        self.assertAlmostEqual(window["minimum_seconds"], 405)
        self.assertAlmostEqual(window["maximum_seconds"], 675)

    def test_pilot_runtime_accepts_estimate_that_overlaps_target(self):
        from recover_long_narration import estimate_runtime_window, require_runtime_window
        window = estimate_runtime_window(75, 180, 1080)
        require_runtime_window(window)

    def test_pilot_runtime_rejects_too_fast_before_remaining_tts_calls(self):
        from recover_long_narration import estimate_runtime_window, require_runtime_window
        window = estimate_runtime_window(35, 180, 1080)
        with self.assertRaisesRegex(SystemExit, "remaining five Gemini segments"):
            require_runtime_window(window)

    def test_pilot_runtime_rejects_too_slow_before_remaining_tts_calls(self):
        from recover_long_narration import estimate_runtime_window, require_runtime_window
        window = estimate_runtime_window(140, 180, 1080)
        with self.assertRaisesRegex(SystemExit, "remaining five Gemini segments"):
            require_runtime_window(window)

    def test_pilot_runtime_rejects_invalid_measurements(self):
        from recover_long_narration import estimate_runtime_window
        with self.assertRaises(ValueError):
            estimate_runtime_window(0, 180, 1080)

    def test_accepts_six_valid_scenes_and_cached_durations(self):
        payload, props = valid_inputs()
        scenes, visuals, narrations, durations, words = validate_recovery_inputs(payload, props)
        self.assertEqual(len(scenes), 6)
        self.assertEqual(len(visuals), 6)
        self.assertEqual(len(narrations), 6)
        self.assertEqual(durations, [60.0] * 6)
        self.assertGreaterEqual(words, 960)
        self.assertLessEqual(words, 1600)


    def test_rejects_808_word_story_before_any_paid_tts_call(self):
        payload, props = valid_inputs()
        # Keep the same six-scene structure but reduce the narration below the
        # absolute six-minute floor. The recovery gate must stop before TTS.
        for scene in payload["long_video"]["scenes"]:
            scene["text"] = " ".join(scene["text"].split()[:135])
        with self.assertRaisesRegex(SystemExit, "expected 960-1600 across 6 scenes"):
            validate_recovery_inputs(payload, props)

    def test_rejects_empty_narration_in_last_scene_before_any_tts_loop(self):
        payload, props = valid_inputs()
        payload["long_video"]["scenes"][5]["text"] = ""
        with self.assertRaisesRegex(SystemExit, "Scene 6 has empty narration"):
            validate_recovery_inputs(payload, props)

    def test_rejects_oversized_scene_before_any_tts_loop(self):
        payload, props = valid_inputs()
        payload["long_video"]["scenes"][5]["text"] = "क" * 12501
        with self.assertRaisesRegex(SystemExit, "12500-character limit"):
            validate_recovery_inputs(payload, props)

    def test_rejects_invalid_last_visual_duration_before_any_tts_loop(self):
        payload, props = valid_inputs()
        props["scenes"][5]["durationInSeconds"] = float("nan")
        with self.assertRaisesRegex(SystemExit, "Scene 6 has invalid cached duration"):
            validate_recovery_inputs(payload, props)


if __name__ == "__main__":
    unittest.main()
