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
            "scenes": [{"text": ("कथा और धर्म का यह महत्वपूर्ण संदेश जीवन में कर्तव्य और धैर्य सिखाता है। " * 20)} for _ in range(6)]
        }
    }
    props = {"scenes": [{"durationInSeconds": 60} for _ in range(6)]}
    return payload, props


class RecoveryPreflightTests(unittest.TestCase):
    def test_accepts_six_valid_scenes_and_cached_durations(self):
        payload, props = valid_inputs()
        scenes, visuals, narrations, durations, words = validate_recovery_inputs(payload, props)
        self.assertEqual(len(scenes), 6)
        self.assertEqual(len(visuals), 6)
        self.assertEqual(len(narrations), 6)
        self.assertEqual(durations, [60.0] * 6)
        self.assertGreaterEqual(words, 700)
        self.assertLessEqual(words, 1200)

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
