import tempfile
import unittest
from pathlib import Path

from scripts.subtitle_sync_qc import compare_scene, inspect


class SubtitleSyncTests(unittest.TestCase):
    def test_accepts_matching_hindi_transcript_and_word_timing(self):
        expected = "राधा कृष्ण से मिलने आई"
        captions = [
            {"word": "राधा", "start": 0.10, "end": 0.42},
            {"word": "कृष्ण", "start": 0.48, "end": 0.82},
            {"word": "से", "start": 0.85, "end": 1.02},
            {"word": "मिलने", "start": 1.05, "end": 1.42},
            {"word": "आई", "start": 1.48, "end": 1.78},
        ]
        recognized = [
            {"word": "राधा", "start": 0.12, "end": 0.40},
            {"word": "कृष्ण", "start": 0.50, "end": 0.80},
            {"word": "से", "start": 0.86, "end": 1.00},
            {"word": "मिलने", "start": 1.08, "end": 1.40},
            {"word": "आई", "start": 1.50, "end": 1.76},
        ]
        result = compare_scene(expected, captions, recognized, 2.0)
        self.assertTrue(result["ok"])
        self.assertLessEqual(result["meanCaptionDriftBeforeCorrectionSeconds"], 0.1)


    def test_corrects_estimated_caption_timings_to_asr_word_boundaries(self):
        expected = "राधा कृष्ण से मिलने आई"
        captions = [
            {"word": "राधा", "start": 0.0, "end": 0.3},
            {"word": "कृष्ण", "start": 0.3, "end": 0.7},
            {"word": "से", "start": 0.7, "end": 0.85},
            {"word": "मिलने", "start": 0.85, "end": 1.4},
            {"word": "आई", "start": 1.4, "end": 1.8},
        ]
        recognized = [
            {"word": "राधा", "start": 0.12, "end": 0.38},
            {"word": "कृष्ण", "start": 0.52, "end": 0.81},
            {"word": "से", "start": 0.90, "end": 1.02},
            {"word": "मिलने", "start": 1.10, "end": 1.42},
            {"word": "आई", "start": 1.52, "end": 1.78},
        ]
        result = compare_scene(expected, captions, recognized, 2.0)
        self.assertTrue(result["ok"])
        corrected = result["_correctedWords"]
        self.assertAlmostEqual(corrected[0]["start"], 0.12)
        self.assertAlmostEqual(corrected[-1]["end"], 1.78)
        self.assertTrue(result["timingCorrectionApplied"])

    def test_repairs_overlapping_asr_word_boundaries(self):
        expected = "कृष्ण सुदामा से मिले"
        captions = [
            {"word": word, "start": i * 0.3, "end": i * 0.3 + 0.2}
            for i, word in enumerate(expected.split())
        ]
        recognized = [
            {"word": "कृष्ण", "start": 0.10, "end": 0.42},
            {"word": "सुदामा", "start": 0.40, "end": 0.40},
            {"word": "से", "start": 0.41, "end": 0.60},
            {"word": "मिले", "start": 0.59, "end": 0.80},
        ]
        result = compare_scene(expected, captions, recognized, 1.0)
        self.assertTrue(result["ok"])
        corrected = result["_correctedWords"]
        for word in corrected:
            self.assertGreater(word["end"], word["start"])
        for left, right in zip(corrected, corrected[1:]):
            self.assertGreaterEqual(right["start"], left["end"])

    def test_accepts_common_hindi_asr_spelling_variants(self):
        expected = "सुदामा के मन में गहरा द्वंद्व"
        captions = [
            {"word": word, "start": i * 0.3, "end": i * 0.3 + 0.2}
            for i, word in enumerate(expected.split())
        ]
        recognized = [
            {"word": "सुदामा", "start": 0.1, "end": 0.3},
            {"word": "के", "start": 0.4, "end": 0.5},
            {"word": "मन", "start": 0.6, "end": 0.8},
            {"word": "में", "start": 0.9, "end": 1.1},
            {"word": "गेह्रा", "start": 1.2, "end": 1.4},
            {"word": "द्वंद", "start": 1.5, "end": 1.7},
        ]
        result = compare_scene(expected, captions, recognized, 2.0)
        self.assertTrue(result["ok"])
        self.assertGreaterEqual(result["captionWordCoverage"], 0.65)

    def test_blocks_wrong_narration(self):
        result = compare_scene(
            "कृष्ण सुदामा से मिले",
            [{"word": "कृष्ण", "start": 0, "end": 0.3}],
            [{"word": "राम", "start": 0, "end": 0.3}],
            1.0,
        )
        self.assertFalse(result["ok"])

    def test_blocks_missing_or_invalid_caption_timing(self):
        result = compare_scene(
            "राधा कृष्ण",
            [{"word": "राधा", "start": 0.8, "end": 0.4}],
            [{"word": "राधा", "start": 0.1, "end": 0.3},
             {"word": "कृष्ण", "start": 0.4, "end": 0.7}],
            1.0,
        )
        self.assertFalse(result["captionTimingValid"])
        self.assertFalse(result["ok"])

    def test_inspect_writes_blocked_report_for_missing_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            props = root / "props.json"
            props.write_text(
                '{"scenes":[{"narration_chunk":"राधा कृष्ण","words":[]}]}',
                encoding="utf-8",
            )
            report = root / "report.json"
            with self.assertRaises(SystemExit):
                inspect(props, root, "chunk_", report,
                        transcriber=lambda _: [])
            saved = __import__("json").loads(report.read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "blocked")
            self.assertTrue(report.is_file())

    def test_normalization_ignores_punctuation_and_spacing(self):
        from scripts.subtitle_sync_qc import tokens
        self.assertEqual(tokens("कृष्ण,   सुदामा!"), ["कृष्ण", "सुदामा"])


if __name__ == "__main__":
    unittest.main()
