"""Tests for no-generation recovery Shorts luma repair."""
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scripts.repair_recovery_shorts_luma import repair


class RecoveryShortsLumaTests(unittest.TestCase):
    def test_reuses_corresponding_long_scene_images_and_crops_to_portrait(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            images = root / "public" / "images"
            images.mkdir(parents=True)
            # Bright, matching scene-4 art already generated for this episode.
            Image.new("RGB", (1600, 900), (150, 120, 90)).save(images / "long4.jpg")
            Image.new("RGB", (896, 1600), (5, 5, 5)).save(images / "dark-short.jpg")
            long_props = {"scenes": [{
                "scene_number": 4,
                "shots": [{"file": "long4.jpg", "beatIndex": 1}],
            }]}
            shorts_props = {"scenes": [{
                "scene_number": 4,
                "shots": [{"file": "dark-short.jpg", "beatIndex": 1}],
            }]}
            lp = root / "long.json"
            sp = root / "shorts.json"
            lp.write_text(json.dumps(long_props), encoding="utf-8")
            sp.write_text(json.dumps(shorts_props), encoding="utf-8")
            old_cwd = Path.cwd()
            try:
                import os
                os.chdir(root)
                report = repair(str(lp), str(sp))
            finally:
                os.chdir(old_cwd)
            updated = json.loads(sp.read_text(encoding="utf-8"))
            replacement = updated["scenes"][0]["shots"][0]["file"]
            image = Image.open(images / replacement)
            self.assertEqual(image.size, (896, 1600))
            self.assertEqual(report["replacementCount"], 1)
            self.assertFalse(report["generatedNewMedia"])
            self.assertEqual(
                updated["scenes"][0]["shots"][0]["recoveryVisualFallback"]["sourceFile"],
                "long4.jpg",
            )

    def test_does_not_replace_shots_that_are_not_dark(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            images = root / "public" / "images"
            images.mkdir(parents=True)
            Image.new("RGB", (1600, 900), (150, 120, 90)).save(images / "long4.jpg")
            Image.new("RGB", (896, 1600), (90, 80, 70)).save(images / "short.jpg")
            lp = root / "long.json"
            sp = root / "shorts.json"
            lp.write_text(json.dumps({"scenes": [{"scene_number": 4, "shots": [{"file": "long4.jpg"}]}]}), encoding="utf-8")
            sp.write_text(json.dumps({"scenes": [{"scene_number": 4, "shots": [{"file": "short.jpg"}]}]}), encoding="utf-8")
            import os
            old_cwd = Path.cwd()
            try:
                os.chdir(root)
                report = repair(str(lp), str(sp))
            finally:
                os.chdir(old_cwd)
            self.assertEqual(report["replacementCount"], 0)
            self.assertEqual(json.loads(sp.read_text())["scenes"][0]["shots"][0]["file"], "short.jpg")


if __name__ == "__main__":
    unittest.main()

# Recovery regression suite is also a trigger for the no-generation asset-recovery workflow.

# Re-run recovery after fixing the GitHub Actions environment export.

# Trigger recovery workflow after thumbnail command fix.
