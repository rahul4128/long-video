"""Regression tests for media-QC runtime bounds derived from narration pace."""
import json
import os
import tempfile
import unittest

from qc import long_runtime_contract


class LongRuntimeContractTests(unittest.TestCase):
    def test_accepts_actual_render_inside_voice_range_even_if_below_target_tolerance(self):
        with tempfile.TemporaryDirectory() as tmp:
            replay = os.path.join(tmp, "replay_inputs.json")
            with open(replay, "w", encoding="utf-8") as f:
                json.dump({"payload": {"_meta": {"narration_pacing": {"words_per_minute": 130}}}}, f)
            contract = long_runtime_contract(900, replay)
        self.assertTrue(contract["ok"])
        self.assertEqual(contract["runtimeBasis"], "actual_narration_words_and_voice_range")
        self.assertAlmostEqual(contract["minSeconds"], 337.5)
        self.assertAlmostEqual(contract["maxSeconds"], 900 / 110 * 60)
        self.assertTrue(contract["minSeconds"] <= 345.3 <= contract["maxSeconds"])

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


if __name__ == "__main__":
    unittest.main()
