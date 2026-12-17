"""Regression tests for media-QC runtime bounds derived from narration pace."""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from qc import long_runtime_contract, visual_integrity


class LongRuntimeContractTests(unittest.TestCase):
    def test_accepts_actual_render_above_six_minute_floor_and_inside_voice_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            replay = os.path.join(tmp, "replay_inputs.json")
            with open(replay, "w", encoding="utf-8") as f:
                json.dump({"payload": {"_meta": {"narration_pacing": {"words_per_minute": 130}}}}, f)
            contract = long_runtime_contract(900, replay)
        self.assertTrue(contract["ok"])
        self.assertEqual(contract["runtimeBasis"], "actual_narration_words_voice_range_and_absolute_runtime_floor")
        self.assertEqual(contract["minSeconds"], 360)
        self.assertAlmostEqual(contract["maxSeconds"], 900 / 110 * 60)
        self.assertTrue(contract["minSeconds"] <= 365 <= contract["maxSeconds"])

    def test_rejects_runtime_faster_than_max_voice_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            replay = os.path.join(tmp, "replay_inputs.json")
            with open(replay, "w", encoding="utf-8") as f:
                json.dump({"payload": {"_meta": {"narration_pacing": {"words_per_minute": 130}}}}, f)
            contract = long_runtime_contract(900, replay)
        self.assertFalse(contract["minSeconds"] <= 330 <= contract["maxSeconds"])

    def test_rejects_runtime_slower_than_min_voice_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            replay = os.path.join(tmp, "replay_inputs.json")
            with open(replay, "w", encoding="utf-8") as f:
                json.dump({"payload": {"_meta": {"narration_pacing": {"words_per_minute": 130}}}}, f)
            contract = long_runtime_contract(900, replay)
        self.assertFalse(contract["minSeconds"] <= 500 <= contract["maxSeconds"])



class BlackScreenParserTests(unittest.TestCase):
    def test_detects_extended_black_screen_interval_from_ffmpeg_log(self):
        streams = [{"codec_type": "video", "width": 1920, "height": 1080}]
        fake = SimpleNamespace(
            returncode=0,
            stderr="black_start:12.000 black_end:16.000 black_duration:4.000",
        )
        normal_luma = SimpleNamespace(
            returncode=0,
            stderr=(
                "lavfi.signalstats.YAVG=80.0\\n"
                "lavfi.signalstats.YAVG=92.0\\n"
                "lavfi.signalstats.YAVG=76.0\\n"
            ),
        )
        with patch("qc.subprocess.run", side_effect=[fake, normal_luma]):
            errors, warnings = visual_integrity("unused.mp4", "long video", streams)
        self.assertTrue(any("extended black-screen interval 12.000-16.000s" in e for e in errors))
        self.assertEqual(warnings, [])

    def test_detects_persistently_dark_frames_even_when_not_pure_black(self):
        streams = [{"codec_type": "video", "width": 1920, "height": 1080}]
        black = SimpleNamespace(returncode=0, stderr="")
        dark = SimpleNamespace(
            returncode=0,
            stderr=(
                "frame:0\\nlavfi.signalstats.YAVG=12.0\\n"
                "frame:1\\nlavfi.signalstats.YAVG=18.0\\n"
                "frame:2\\nlavfi.signalstats.YAVG=20.0\\n"
                "frame:3\\nlavfi.signalstats.YAVG=45.0\\n"
            ),
        )
        with patch("qc.subprocess.run", side_effect=[black, dark]):
            errors, warnings = visual_integrity("unused.mp4", "long video", streams)
        self.assertTrue(any("persistently dark frames" in e for e in errors))
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
