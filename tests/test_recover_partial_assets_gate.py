"""Fail-closed tests for partial-asset recovery identity gates."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from recover_partial_assets import validate_identity_gate


def passed_identity():
    return {
        "status": "passed",
        "long": {"blocked": [], "verified": 4},
        "shorts": {"blocked": [], "verified": 2},
    }


def passed_alignment():
    return {"status": "metadata_only_not_visual_proof", "issues": []}


class RecoveryIdentityGateTests(unittest.TestCase):
    def test_accepts_passed_identity_and_clean_alignment(self):
        validate_identity_gate(passed_identity(), passed_alignment())

    def test_accepts_review_required_identity_report_when_no_shots_are_blocked(self):
        report = passed_identity()
        report["status"] = "review_required"
        report["totalBlocked"] = 0
        report["totalReviewRequired"] = 37
        report["long"]["reviewRequired"] = [{"file": "scene_1_b1.jpg"}]
        validate_identity_gate(report, passed_alignment())

    def test_rejects_review_required_identity_report_with_blocked_shots(self):
        report = passed_identity()
        report["status"] = "review_required"
        report["totalBlocked"] = 1
        report["long"]["blocked"] = [{"scene": 1}]
        with self.assertRaisesRegex(ValueError, "manual-review identity report still has blocked shots"):
            validate_identity_gate(report, passed_alignment())

    def test_rejects_blocked_identity_report(self):
        report = passed_identity()
        report["status"] = "blocked"
        report["long"]["blocked"] = [{"scene": 2, "shot": 1}]
        with self.assertRaisesRegex(ValueError, "identity report status is not passed"):
            validate_identity_gate(report, passed_alignment())

    def test_rejects_missing_format_report(self):
        report = passed_identity()
        del report["shorts"]
        with self.assertRaisesRegex(ValueError, "missing shorts verification details"):
            validate_identity_gate(report, passed_alignment())

    def test_rejects_nonempty_blocked_list_even_if_status_claims_passed(self):
        report = passed_identity()
        report["long"]["blocked"] = [{"scene": 1}]
        with self.assertRaisesRegex(ValueError, "blocked shot"):
            validate_identity_gate(report, passed_alignment())

    def test_rejects_missing_identity_report(self):
        with self.assertRaisesRegex(ValueError, "identity report is missing"):
            validate_identity_gate(None, passed_alignment())

    def test_rejects_missing_alignment_report(self):
        with self.assertRaisesRegex(ValueError, "alignment report is missing"):
            validate_identity_gate(passed_identity(), None)

    def test_allows_explicit_manual_review_report_only_as_private_draft(self):
        report = {
            "status": "manual_review_required",
            "aiImagesRequireManualReview": 41,
            "issues": [
                {
                    "reason": "ai_image_semantics_not_visually_verified",
                    "sceneActionVerification": "ambiguous_or_mismatch",
                },
                {
                    "reason": "ai_image_semantics_not_visually_verified",
                    "sceneActionVerification": "model_supported",
                },
            ],
        }
        result = validate_identity_gate(passed_identity(), report)
        self.assertEqual(result["mode"], "private_review_only")
        self.assertEqual(result["reviewIssueCount"], 2)
        self.assertEqual(result["flaggedSceneActions"], 1)

    def test_rejects_manual_review_status_with_unknown_issue_reason(self):
        report = {
            "status": "manual_review_required",
            "aiImagesRequireManualReview": 1,
            "issues": [{"reason": "unrecognized_hard_failure"}],
        }
        with self.assertRaisesRegex(ValueError, "unsupported issue type"):
            validate_identity_gate(passed_identity(), report)

    def test_rejects_manual_review_status_without_declared_review_count(self):
        report = {
            "status": "manual_review_required",
            "aiImagesRequireManualReview": 0,
            "issues": [],
        }
        with self.assertRaisesRegex(ValueError, "no declared AI-image review count"):
            validate_identity_gate(passed_identity(), report)

    def test_rejects_blocked_scene_alignment(self):
        report = passed_alignment()
        report["status"] = "blocked"
        report["issues"] = [{"format": "Long", "scene": 3}]
        with self.assertRaisesRegex(ValueError, "alignment report is blocked"):
            validate_identity_gate(passed_identity(), report)


if __name__ == "__main__":
    unittest.main()
