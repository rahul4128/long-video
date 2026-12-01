"""Regression tests for final Long/Short media duration and word limits."""
import unittest

import qc


class LongAndShortMediaQCTests(unittest.TestCase):
    def test_long_video_uses_six_to_ten_minute_word_range(self):
        self.assertEqual(
            qc.DURATION_RULES[qc.LONG_PATH],
            ("public/props.json", "long video", 700, 1200, 700, 1200),
        )

    def test_long_video_uses_six_to_ten_minute_runtime_window(self):
        self.assertEqual(qc.ABSOLUTE_DURATION_SECONDS[qc.LONG_PATH], (360, 600))

    def test_shorts_contract_remains_seventy_to_one_hundred_ten_words(self):
        self.assertEqual(
            qc.DURATION_RULES[qc.SHORTS_PATH],
            ("public/props_shorts.json", "Short", 70, 110, 70, 110),
        )
        self.assertEqual(qc.ABSOLUTE_DURATION_SECONDS[qc.SHORTS_PATH], (25, 60))


if __name__ == "__main__":
    unittest.main()
