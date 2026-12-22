import tempfile
import unittest
from pathlib import Path

from scripts.visual_identity_verifier import verify_named_identity, verify_scene_action


class VisualIdentityVerifierTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.image = Path(self.tmp.name) / "scene.jpg"
        self.image.write_bytes(b"test image bytes")

    def tearDown(self):
        self.tmp.cleanup()

    def test_krishna_image_with_clear_contrastive_score_passes(self):
        verdict = verify_named_identity(
            self.image, "Lord Krishna advises Arjuna",
            scorer=lambda path, prompts: [29.0, 18.0, 15.0],
        )
        self.assertTrue(verdict["verified"])
        self.assertEqual(verdict["reason"], "contrastive_identity_match")

    def test_krishna_identity_prompts_require_distinctive_iconography(self):
        from scripts.visual_identity_verifier import (
            IDENTITY_DESCRIPTIONS, IDENTITY_EXCLUSIONS, IDENTITY_PROMPTS,
        )
        expected = IDENTITY_PROMPTS["krishna"][0].casefold()
        self.assertIn("blue-skinned", expected)
        self.assertIn("peacock-feather mukut", expected)
        self.assertIn("yellow pitambara", expected)
        self.assertIn("karna", IDENTITY_PROMPTS["krishna"][1].casefold())
        self.assertIn("peacock-feather mukut", IDENTITY_DESCRIPTIONS["krishna"].casefold())
        self.assertIn("not karna", IDENTITY_EXCLUSIONS["krishna"].casefold())

    def test_buddha_image_misidentified_as_krishna_is_blocked(self):
        verdict = verify_named_identity(
            self.image, "Lord Krishna advises Arjuna",
            scorer=lambda path, prompts: [17.0, 31.0, 16.0],
        )
        self.assertFalse(verdict["verified"])
        self.assertEqual(verdict["reason"], "identity_score_below_threshold")

    def test_ambiguous_identity_is_blocked(self):
        verdict = verify_named_identity(
            self.image, "Lord Krishna advises Arjuna",
            scorer=lambda path, prompts: [27.0, 25.0, 14.0],
        )
        self.assertFalse(verdict["verified"])
        self.assertEqual(verdict["reason"], "identity_ambiguous_or_mismatch")

    def test_verifier_unavailable_fails_closed(self):
        def unavailable(path, prompts):
            raise RuntimeError("model unavailable")
        verdict = verify_named_identity(
            self.image, "Lord Krishna advises Arjuna", scorer=unavailable,
        )
        self.assertFalse(verdict["verified"])
        self.assertEqual(verdict["reason"], "identity_verifier_unavailable")

    def test_krishna_and_arjuna_scene_verifies_both_named_subjects(self):
        calls = []
        def scorer(path, prompts):
            calls.append(prompts)
            return [29.0, 18.0, 15.0]
        verdict = verify_named_identity(
            self.image, "Lord Krishna advises Arjuna", scorer=scorer,
        )
        self.assertTrue(verdict["verified"])
        self.assertEqual(set(verdict["entities"]), {"krishna", "arjuna"})
        self.assertEqual(len(calls), 2)

    def test_karna_identity_is_supported_and_verified(self):
        verdict = verify_named_identity(
            self.image, "Karna stands with Duryodhana on the battlefield",
            scorer=lambda path, prompts: [29.0, 18.0, 15.0],
        )
        self.assertTrue(verdict["verified"])
        self.assertIn("karna", verdict["entities"])

    def test_karna_excludes_deity_and_statue_substitutions(self):
        from scripts.visual_identity_verifier import IDENTITY_EXCLUSIONS
        exclusion = IDENTITY_EXCLUSIONS["karna"].casefold()
        self.assertIn("shiva", exclusion)
        self.assertIn("statue", exclusion)
        self.assertIn("deity", exclusion)

    def test_every_visual_matcher_identity_has_a_verifier_prompt(self):
        from visual_matcher import ENTITY_ALIASES
        from scripts.visual_identity_verifier import IDENTITY_PROMPTS
        self.assertEqual(set(ENTITY_ALIASES), set(IDENTITY_PROMPTS))

    def test_new_story_entity_uses_dynamic_context_prompts(self):
        prompts_seen = []

        def scorer(path, prompts):
            prompts_seen.append(prompts)
            return [29.0, 17.0, 12.0]

        verdict = verify_named_identity(
            self.image,
            "A cinematic scene in an ancient palace",
            "Shakuni stands beside the royal dice table",
            entities=["Shakuni"],
            scorer=scorer,
        )
        self.assertTrue(verdict["verified"])
        self.assertEqual(verdict["dynamicEntities"], ["Shakuni"])
        self.assertIn("Shakuni", prompts_seen[0][0])
        self.assertIn("ancient palace", prompts_seen[0][0])

    def test_ambiguous_vidur_is_flagged_for_human_review_not_hidden(self):
        verdict = verify_named_identity(
            self.image, "Vidur advises the king in Hastinapur",
            entities=["Vidur"],
            scorer=lambda path, prompts: [26.0, 29.0, 17.0],
        )
        self.assertTrue(verdict["verified"])
        self.assertEqual(verdict["status"], "manual_review")
        self.assertTrue(verdict["reviewRequired"])
        self.assertEqual(verdict["reviewRequiredEntities"], ["vidur"])

    def test_ambiguous_kunti_is_flagged_for_human_review_not_hard_blocked(self):
        verdict = verify_named_identity(
            self.image, "Kunti comforts the Pandavas in the palace",
            entities=["Kunti"],
            scorer=lambda path, prompts: [24.5, 28.5, 17.0],
        )
        self.assertTrue(verdict["verified"])
        self.assertEqual(verdict["status"], "manual_review")
        self.assertTrue(verdict["reviewRequired"])
        self.assertEqual(verdict["reviewRequiredEntities"], ["kunti"])
        self.assertEqual(verdict["scores"]["kunti"]["verificationMode"], "curated_identity")

    def test_strong_kunti_mismatch_remains_blocked(self):
        verdict = verify_named_identity(
            self.image, "Kunti comforts the Pandavas in the palace",
            entities=["Kunti"],
            scorer=lambda path, prompts: [12.0, 29.0, 17.0],
        )
        self.assertFalse(verdict["verified"])
        self.assertEqual(verdict["reason"], "identity_score_below_threshold")

    def test_strong_vidur_mismatch_remains_blocked(self):
        verdict = verify_named_identity(
            self.image, "Vidur advises the king in Hastinapur",
            entities=["Vidur"],
            scorer=lambda path, prompts: [12.0, 29.0, 17.0],
        )
        self.assertFalse(verdict["verified"])
        self.assertEqual(verdict["reason"], "identity_score_below_threshold")

    def test_borderline_karna_identity_requires_review(self):
        verdict = verify_named_identity(
            self.image, "Karna stands with the Kauravas",
            entities=["Karna"],
            scorer=lambda path, prompts: [15.75, 20.84, 17.0],
        )
        self.assertTrue(verdict["verified"])
        self.assertEqual(verdict["status"], "manual_review")
        self.assertEqual(verdict["reviewRequiredEntities"], ["karna"])

    def test_vidur_uses_curated_identity_prompts(self):
        seen = []
        verdict = verify_named_identity(
            self.image, "Vidur advises the king in the Hastinapur court",
            entities=["Vidur"],
            scorer=lambda path, prompts: (seen.append(prompts) or [29.0, 18.0, 15.0]),
        )
        self.assertTrue(verdict["verified"])
        self.assertEqual(verdict["entities"], ["vidur"])
        self.assertEqual(verdict["scores"]["vidur"]["verificationMode"], "curated_identity")
        self.assertIn("Vidura", seen[0][0])

    def test_declared_visible_entity_ignores_other_character_only_mentioned_in_narration(self):
        calls = []
        verdict = verify_named_identity(
            self.image,
            "Vidur explains why Karna's greatness is remembered in the Mahabharata",
            entities=["Vidur"],
            scorer=lambda path, prompts: (calls.append(prompts) or [29.0, 18.0, 15.0]),
        )
        self.assertTrue(verdict["verified"])
        self.assertEqual(verdict["entities"], ["vidur"])
        self.assertEqual(len(calls), 1)

    def test_location_labels_are_not_treated_as_character_identities(self):
        calls = []
        verdict = verify_named_identity(
            self.image, "A view of the Hastinapur Court and palace",
            entities=["Hastinapur Court", "Palace"],
            scorer=lambda path, prompts: (calls.append(prompts) or [29.0, 18.0, 15.0]),
        )
        self.assertTrue(verdict["verified"])
        self.assertFalse(verdict["required"])
        self.assertEqual(calls, [])

    def test_scene_action_match_is_supported_by_contrastive_score(self):
        prompts_seen = []
        def scorer(path, prompts):
            prompts_seen.extend(prompts)
            return [29.0, 18.0, 15.0]
        verdict = verify_scene_action(
            self.image, subject="Arjuna", action="drawing his bow",
            setting="Kurukshetra battlefield", scorer=scorer,
        )
        self.assertTrue(verdict["verified"])
        self.assertEqual(verdict["status"], "model_supported")
        self.assertIn("drawing his bow", prompts_seen[0])
        self.assertIn("Kurukshetra battlefield", prompts_seen[0])

    def test_scene_action_mismatch_is_flagged_not_accepted(self):
        verdict = verify_scene_action(
            self.image, subject="Arjuna", action="drawing his bow",
            setting="Kurukshetra battlefield",
            scorer=lambda path, prompts: [20.0, 27.0, 15.0],
        )
        self.assertFalse(verdict["verified"])
        self.assertEqual(verdict["status"], "ambiguous_or_mismatch")

    def test_scene_action_without_explicit_action_is_not_checked(self):
        verdict = verify_scene_action(self.image, subject="Arjuna")
        self.assertFalse(verdict["required"])
        self.assertEqual(verdict["status"], "not_checked")

    def test_scene_action_verifier_failure_is_reported_as_unavailable(self):
        def offline(path, prompts):
            raise RuntimeError("offline")
        verdict = verify_scene_action(self.image, action="drawing his bow", scorer=offline)
        self.assertEqual(verdict["status"], "unavailable")
        self.assertFalse(verdict["verified"])

    def test_non_named_scene_does_not_require_identity_model(self):
        verdict = verify_named_identity(self.image, "A peaceful sunrise over a river")
        self.assertTrue(verdict["verified"])
        self.assertFalse(verdict["required"])


if __name__ == "__main__":
    unittest.main()
