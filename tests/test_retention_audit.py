import unittest

from retention_audit import audit_opening


class OpeningRetentionAuditTests(unittest.TestCase):
    def test_flags_generic_weak_opening(self):
        payload = {"long_video": {"scenes": [
            {"text": "नमस्कार दोस्तों आज की इस वीडियो में हम आपको एक बहुत ही अद्भुत कथा बताने जा रहे हैं।"},
            {"text": "इस कथा में आगे चलकर बहुत कुछ हुआ।"},
        ]}}
        report = audit_opening(payload)
        self.assertTrue(report["advisoryOnly"])
        self.assertTrue(report["genericOpeningDetected"])
        self.assertIn("generic_greeting_or_video_intro_at_start", report["warnings"])
        self.assertFalse(report["checks"]["noGenericIntro"])

    def test_accepts_curiosity_and_stakes_in_opening(self):
        payload = {"long_video": {"scenes": [
            {"text": "क्या अभिमन्यु जानता था कि चक्रव्यूह में अकेले प्रवेश करना उसके जीवन का सबसे कठिन फैसला बन जाएगा?"},
            {"text": "लेकिन युद्धभूमि में उसके सामने ऐसा खतरा था जिससे पूरी सेना पीछे हट रही थी।"},
        ]}}
        report = audit_opening(payload)
        self.assertTrue(report["checks"]["firstTwoScenesHaveCuriositySignal"])
        self.assertTrue(report["checks"]["firstTwoScenesHaveStakesSignal"])
        self.assertTrue(report["checks"]["noGenericIntro"])
        self.assertEqual(report["warnings"], [])

    def test_accepts_json_encoded_make_payload(self):
        import json
        payload = {"long_video": {"scenes": [
            {"text": "क्या यह निर्णय पूरे राज्य के लिए सबसे बड़ा खतरा बन सकता था?"}
        ]}}
        report = audit_opening(json.dumps(payload, ensure_ascii=False))
        self.assertGreater(report["openingWordCount"], 0)

    def test_empty_payload_is_advisory_not_crash(self):
        report = audit_opening({})
        self.assertIn("opening_scene_missing", report["warnings"])


if __name__ == "__main__":
    unittest.main()
