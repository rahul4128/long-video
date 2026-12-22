import tempfile
import unittest
from pathlib import Path

from scripts.build_identity_review_queue import build_queue, write_queue


class IdentityReviewQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "scene.jpg").write_bytes(b"actual image bytes")

    def tearDown(self):
        self.temp.cleanup()

    def test_creates_pending_hash_pinned_review_row(self):
        report = {
            "long": {"reviewRequired": [{
                "scene": 2, "shot": 1, "beat": 3, "file": "scene.jpg",
                "entities": ["vidur"], "scores": {"vidur": {"margin": -2.1}},
            }]},
            "shorts": {"reviewRequired": []},
        }
        rows = build_queue(report, self.root)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["decision"], "pending")
        self.assertEqual(len(rows[0]["sha256"]), 64)
        self.assertEqual(rows[0]["entities"], '["vidur"]')
        csv_path, json_path = self.root / "queue.csv", self.root / "queue.json"
        payload = write_queue(rows, csv_path, json_path)
        self.assertTrue(csv_path.is_file())
        self.assertEqual(payload["approvedCount"], 0)
        self.assertEqual(payload["status"], "pending")

    def test_missing_image_fails_closed(self):
        report = {"long": {"reviewRequired": [{"file": "missing.jpg"}]}}
        with self.assertRaisesRegex(ValueError, "missing or empty"):
            build_queue(report, self.root)

    def test_no_review_items_produces_empty_queue(self):
        payload = write_queue([], self.root / "queue.csv", self.root / "queue.json")
        self.assertEqual(payload["status"], "no_manual_review_items")
        self.assertEqual(payload["reviewCount"], 0)


if __name__ == "__main__":
    unittest.main()
