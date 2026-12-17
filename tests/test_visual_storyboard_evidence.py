import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import visual_storyboard


class VisualStoryboardEvidenceTests(unittest.TestCase):
    def test_ai_images_are_explicitly_marked_for_manual_semantic_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "images"
            output = root / "out"
            media.mkdir()
            output.mkdir()
            image_path = media / "ai.jpg"
            image_path.write_bytes(b"test")
            scenes = [{
                "visualBeats": [{
                    "beatIndex": 1,
                    "narrationText": "कृष्ण ने अर्जुन को उत्तर दिया",
                    "subject": "Krishna and Arjuna",
                    "action": "Krishna explaining",
                    "setting": "Kurukshetra",
                }],
                "shots": [{
                    "beatIndex": 1, "source": "ai_image", "file": "ai.jpg",
                    "type": "image", "narrationCue": "कृष्ण ने अर्जुन को उत्तर दिया",
                }],
            }]
            with patch.object(visual_storyboard, "ROOT_MEDIA", media), \
                 patch.object(visual_storyboard, "OUTPUT", output):
                visual_storyboard.storyboard("shorts", scenes)
                item = json.loads((output / "visual_storyboard_shorts.json").read_text())[0]
            self.assertEqual(item["semanticVerification"], "manual_review_required")
            self.assertIn("कृष्ण", item["narration"])
            self.assertEqual(item["subject"], "Krishna and Arjuna")
            self.assertEqual(item["action"], "Krishna explaining")

    def test_scene_action_status_is_exposed_in_storyboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "images"
            output = root / "out"
            media.mkdir()
            output.mkdir()
            (media / "ai.jpg").write_bytes(b"test")
            with patch.object(visual_storyboard, "ROOT_MEDIA", media), \
                 patch.object(visual_storyboard, "OUTPUT", output):
                visual_storyboard.storyboard("long", [{
                    "visualBeats": [{"beatIndex": 1, "action": "drawing his bow"}],
                    "shots": [{
                        "beatIndex": 1, "source": "ai_image", "file": "ai.jpg",
                        "type": "image",
                        "sceneActionVerification": {
                            "status": "ambiguous_or_mismatch",
                            "expected_score": 20.0,
                            "strongest_rival_score": 27.0,
                            "margin": -7.0,
                        },
                    }],
                }])
                item = json.loads((output / "visual_storyboard_long.json").read_text())[0]
            self.assertEqual(item["sceneActionVerification"], "ambiguous_or_mismatch")
            self.assertEqual(item["sceneActionScores"]["margin"], -7.0)

    def test_html_review_report_escapes_text_and_includes_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            with patch.object(visual_storyboard, "OUTPUT", output):
                visual_storyboard.write_review_html([{
                    "format": "long", "scene": 1, "shot": 2, "beat": 2,
                    "narration": "<script>alert(1)</script>", "subject": "Arjun",
                    "action": "drawing his bow", "setting": "Kurukshetra",
                    "source": "ai_image", "file": "missing.jpg", "type": "image",
                    "namedIdentityVerification": "verified",
                    "sceneActionVerification": "ambiguous_or_mismatch",
                    "sceneActionScores": {"expected": 20, "rival": 27, "margin": -7},
                }])
                report = (output / "visual_review_report.html").read_text()
                self.assertIn("Scene 1", report)
                self.assertIn("ambiguous_or_mismatch", report)
                self.assertIn("Expected: 20", report)
                self.assertNotIn("<script>alert(1)</script>", report)
                self.assertTrue((output / "visual_review_thumbs" / "long_0001.jpg").is_file())

    def test_verified_named_identity_is_reported_without_claiming_full_scene_proof(self):
        shot = {"source": "ai_image", "identityVerification": {"verified": True}}
        self.assertEqual(visual_storyboard._named_identity_status(shot), "verified")

    def test_accepted_retry_identity_is_reported(self):
        shot = {"source": "ai_image", "identityVerification": {
            "retryAccepted": True, "retryVerdict": {"verified": True}
        }}
        self.assertEqual(visual_storyboard._named_identity_status(shot), "verified_after_retry")

    def test_missing_identity_verification_remains_unverified(self):
        self.assertEqual(visual_storyboard._named_identity_status({"source": "ai_image"}), "not_checked")

    def test_stock_metadata_is_not_misrepresented_as_visual_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / "images"
            media.mkdir()
            (media / "stock.jpg").write_bytes(b"test")
            with patch.object(visual_storyboard, "ROOT_MEDIA", media):
                items = visual_storyboard.storyboard("long", [{
                    "shots": [{
                        "source": "pexels", "file": "stock.jpg", "type": "image",
                        "scoreBreakdown": {"semantic": 0.8},
                    }],
                }])
            self.assertEqual(items, 1)


if __name__ == "__main__":
    unittest.main()
