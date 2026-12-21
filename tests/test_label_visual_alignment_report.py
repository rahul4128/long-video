import unittest

from scripts.label_visual_alignment_report import label_report


class LabelVisualAlignmentReportTests(unittest.TestCase):
    def setUp(self):
        self.long = {"scenes": [{"shots": [
            {"type": "image", "file": "long_1.jpg", "beatIndex": 1},
        ]}]}
        self.shorts = {"scenes": [{"shots": [
            {"type": "image", "file": "short_1.jpg", "beatIndex": 1},
        ]}]}

    def test_labels_by_exact_file_and_preserves_scores(self):
        report = {"issues": [{
            "format": None, "scene": 1, "beat": 1, "file": "long_1.jpg",
            "sceneActionScores": {"expected": 22.5, "rival": 20.0, "margin": 2.5},
        }, {
            "format": None, "scene": 1, "beat": 1, "file": "short_1.jpg",
        }]}
        result = label_report(report, self.long, self.shorts)
        self.assertEqual([x["format"] for x in result["issues"]], ["long", "shorts"])
        self.assertEqual(result["issues"][0]["sceneActionScores"]["margin"], 2.5)
        self.assertEqual(result["formatLabeling"]["labeledIssues"], 2)

    def test_fails_closed_for_missing_file_mapping(self):
        with self.assertRaisesRegex(ValueError, "matches=0"):
            label_report({"issues": [{"file": "missing.jpg"}]}, self.long, self.shorts)

    def test_fails_closed_for_ambiguous_file_mapping(self):
        duplicate = {"scenes": [{"shots": [
            {"type": "image", "file": "long_1.jpg", "beatIndex": 1},
        ]}]}
        with self.assertRaisesRegex(ValueError, "matches=2"):
            label_report({"issues": [{"file": "long_1.jpg"}]}, self.long, duplicate)

    def test_fails_closed_when_scene_or_beat_disagrees(self):
        with self.assertRaisesRegex(ValueError, "scene mismatch"):
            label_report(
                {"issues": [{"file": "long_1.jpg", "scene": 2}]},
                self.long, self.shorts,
            )


if __name__ == "__main__":
    unittest.main()
