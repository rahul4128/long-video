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
