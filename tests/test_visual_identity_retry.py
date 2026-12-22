"""Focused regression tests for the named-image retry path in generate_assets.py.

The production script has import-time pipeline side effects, so load only the
actual function AST and inject its external dependencies for deterministic tests.
"""
import ast
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from visual_matcher import extract_visual_requirements
import scripts.visual_identity_verifier as identity_verifier


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "generate_assets.py"


def load_retry_function():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"), filename=str(SOURCE))
    node = next(
        item for item in tree.body
        if isinstance(item, ast.FunctionDef)
        and item.name == "verify_and_retry_named_ai_images"
    )
    module = ast.Module(body=[node], type_ignores=[])
    namespace = {
        "os": os,
        "extract_visual_requirements": extract_visual_requirements,
        "_valid_generated_image": lambda path: Path(path).is_file()
        and Path(path).stat().st_size > 0,
        "generate_ai_image": None,
    }
    exec(compile(module, str(SOURCE), "exec"), namespace)
    return namespace["verify_and_retry_named_ai_images"], namespace


class NamedIdentityRetryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_cwd = os.getcwd()
        os.chdir(self.temp.name)
        Path("public/images").mkdir(parents=True)
        Path("public/images/original.jpg").write_bytes(b"original-image")
        self.scenes = [{
            "visualBeats": [{
                "beatIndex": 1,
                "narrationText": "Lord Krishna advises Arjuna",
                "subject": "Lord Krishna",
                "action": "teaching Arjuna",
            }],
            "shots": [{
                "type": "image",
                "source": "ai_image",
                "file": "original.jpg",
                "beatIndex": 1,
                "visualPrompt": "Krishna teaching Arjuna",
            }],
        }]
        self.retry, self.namespace = load_retry_function()

    def tearDown(self):
        os.chdir(self.old_cwd)
        self.temp.cleanup()

    def test_rejected_image_is_regenerated_and_replacement_accepted(self):
        verdicts = [
            {"verified": False, "reason": "identity_ambiguous_or_mismatch"},
            {"verified": True, "reason": "contrastive_identity_match"},
        ]
        prompts = []

        def generate(prompt, dest, **kwargs):
            prompts.append(prompt)
            Path(dest).write_bytes(b"verified-replacement")
            return True

        self.namespace["generate_ai_image"] = generate
        with patch.object(identity_verifier, "verify_named_identity",
                          side_effect=verdicts):
            report = self.retry(self.scenes, "long", "landscape")

        shot = self.scenes[0]["shots"][0]
        self.assertEqual(report["retried"], 1)
        self.assertEqual(report["replaced"], 1)
        self.assertFalse(report["blocked"])
        self.assertNotEqual(shot["file"], "original.jpg")
        self.assertTrue(shot["identityVerification"]["retryAccepted"])
        self.assertIn("NOT Gautama Buddha", prompts[0])
        self.assertIn("peacock-feather mukut", prompts[0])
        self.assertIn("yellow pitambara", prompts[0])
        self.assertIn("NOT Karna", prompts[0])
        self.assertTrue(Path("public/images", shot["file"]).is_file())

    def test_new_story_character_is_regenerated_without_catalogue_entry(self):
        scene = [{
            "visualBeats": [{
                "beatIndex": 1,
                "narrationText": "Shakuni rolls the royal dice in Hastinapura",
                "subject": "Shakuni",
                "action": "rolling the dice",
            }],
            "shots": [{
                "type": "image",
                "source": "ai_image",
                "file": "original.jpg",
                "beatIndex": 1,
                "subject": "Shakuni",
                "visualPrompt": "Shakuni at an ancient Indian royal dice table",
            }],
        }]
        verdicts = [
            {"verified": False, "reason": "identity_ambiguous_or_mismatch",
             "entities": ["Shakuni"], "dynamicEntities": ["Shakuni"]},
            {"verified": True, "reason": "contrastive_identity_match",
             "entities": ["Shakuni"], "dynamicEntities": ["Shakuni"]},
        ]
        prompts = []

        def generate(prompt, dest, **kwargs):
            prompts.append(prompt)
            Path(dest).write_bytes(b"verified-shakuni-image")
            return True

        self.namespace["generate_ai_image"] = generate
        with patch.object(identity_verifier, "verify_named_identity",
                          side_effect=verdicts):
            report = self.retry(scene, "long", "landscape")

        self.assertEqual(report["retried"], 1)
        self.assertEqual(report["replaced"], 1)
        self.assertFalse(report["blocked"])
        self.assertIn("Shakuni", prompts[0])
        self.assertIn("Hastinapura", prompts[0])
        self.assertNotIn("religious figure", prompts[0])

    def test_failed_replacement_blocks_without_replacing_original(self):
        self.namespace["generate_ai_image"] = (
            lambda prompt, dest, **kwargs: (Path(dest).write_bytes(b"bad-retry") or True)
        )
        verdict = {"verified": False, "reason": "identity_score_below_threshold"}
        with patch.object(identity_verifier, "verify_named_identity",
                          return_value=verdict):
            report = self.retry(self.scenes, "long", "landscape")

        self.assertEqual(report["retried"], 1)
        self.assertEqual(report["replaced"], 0)
        self.assertEqual(report["blocked"][0]["reason"],
                         "identity_retry_verification_failed")
        self.assertEqual(self.scenes[0]["shots"][0]["file"], "original.jpg")
        self.assertFalse(list(Path("public/images").glob("identity_retry_*.jpg")))


if __name__ == "__main__":
    unittest.main()
