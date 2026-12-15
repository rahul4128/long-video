"""Regression tests for metadata-driven final Long media duration and Short limits."""
import json
import tempfile
import unittest

import qc


class LongAndShortMediaQCTests(unittest.TestCase):
    def test_long_word_and_runtime_bounds_follow_episode_metadata(self):
        replay = {
            "payload": json.dumps({
                "_meta": {
                    "target_duration_minutes": 8,
                    "narration_pacing": {"words_per_minute": 130},
                }
            })
        }
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".json") as handle:
            json.dump(replay, handle)
            handle.flush()
            contract = qc.long_runtime_contract(1040, handle.name)
        self.assertTrue(contract["ok"])
        self.assertEqual(contract["targetMinutes"], 8)
        self.assertEqual(contract["wordsPerMinute"], 130)
        self.assertEqual(contract["minWords"], 884)
        self.assertEqual(contract["maxWords"], 1196)
        self.assertEqual(contract["minSeconds"], 390)
        self.assertAlmostEqual(contract["maxSeconds"], 1040 / 110 * 60)

    def test_long_contract_changes_when_target_duration_or_pace_changes(self):
        replay = {
            "payload": {
                "_meta": {
                    "target_duration_minutes": 6.5,
                    "narration_pacing": {"words_per_minute": 140},
                }
            }
        }
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".json") as handle:
            json.dump(replay, handle)
            handle.flush()
            contract = qc.long_runtime_contract(910, handle.name)
        self.assertTrue(contract["ok"])
        self.assertEqual(contract["minWords"], 773)
        self.assertEqual(contract["maxWords"], 1047)
        self.assertEqual(contract["minSeconds"], 360)\n        self.assertEqual(contract["runtimeBasis"], "actual_narration_words_voice_range_and_absolute_runtime_floor")
        self.assertAlmostEqual(contract["maxSeconds"], 910 / 110 * 60)

    def test_inferred_long_target_cannot_pass_below_six_minutes(self):
        # Regression for the 808-word episode whose missing declared target
        # caused a 5:18 render to pass final media QC.
        replay = {"payload": {"_meta": {"narration_pacing": {"words_per_minute": 130}}}}
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".json") as handle:
            json.dump(replay, handle)
            handle.flush()
            contract = qc.long_runtime_contract(808, handle.name)
        self.assertTrue(contract["ok"])
        self.assertEqual(contract["source"], "inferred_from_narration")
        self.assertEqual(contract["minSeconds"], 360)
        self.assertGreater(contract["minSeconds"], 318.7)

    def test_shorts_contract_remains_standalone_and_bounded(self):
        self.assertEqual(
            qc.DURATION_RULES[qc.SHORTS_PATH],
            ("public/props_shorts.json", "Short", 70, 110, 70, 110),
        )
        self.assertEqual(qc.ABSOLUTE_DURATION_SECONDS[qc.SHORTS_PATH], (25, 60))


if __name__ == "__main__":
    unittest.main()
