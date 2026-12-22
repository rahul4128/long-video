import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scripts.build_visual_review_contact_sheet import build_entries, make_sheet


class VisualReviewContactSheetTests(unittest.TestCase):
    def test_entries_join_identity_and_alignment_by_exact_filename(self):
        props = {"scenes": [{
            "scene_number": 7,
            "narration_chunk": "Narration",
            "visualBeats": [{"beatIndex": 2, "subject": "Vidur", "action": "speaking", "setting": "court"}],
            "shots": [{"type": "image", "file": "vidur.jpg", "beatIndex": 2, "narrationCue": "Vidur speaks"}],
        }]}
        identity = {"long": {"reviewRequired": [{
            "file": "vidur.jpg", "entities": ["vidur"],
            "scores": {"vidur": {"expected_score": 25, "strongest_rival_score": 29, "margin": -4}},
        }]}}
        alignment = {"issues": [{
            "file": "vidur.jpg", "reason": "ai_image_semantics_not_visually_verified",
            "sceneActionVerification": {"status": "ambiguous_or_mismatch"},
        }]}
        entries = build_entries("long", props, identity, alignment)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["scene"], 7)
        self.assertEqual(entries[0]["identity_status"], "manual_review")
        self.assertEqual(entries[0]["scene_action_status"], "ambiguous_or_mismatch")
        self.assertEqual(entries[0]["narration"], "Vidur speaks")

    def test_contact_sheet_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            image_path = Path(tmp) / "test.jpg"
            Image.new("RGB", (80, 60), "white").save(image_path)
            entries = [{
                "image_path": str(image_path), "file": "test.jpg", "scene": 1, "beat": 1,
                "subject": "Test", "identity_status": "manual_review",
                "scene_action_status": "ambiguous", "narration": "Test narration",
                "action": "speaking", "setting": "court", "identity_scores": {},
            }]
            outputs = make_sheet(entries, Path(tmp) / "sheet.jpg", "Test")
            self.assertEqual(len(outputs), 1)
            self.assertTrue(Path(outputs[0]).is_file())


if __name__ == "__main__":
    unittest.main()
