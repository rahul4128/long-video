import os
import unittest
from unittest.mock import patch, Mock
from scripts.online_visual_sources import normalize_license, discover_youtube_creative_commons


class OnlineVisualSourceLicenseTests(unittest.TestCase):
    def test_accepts_explicit_permissive_licenses(self):
        self.assertEqual(normalize_license("https://creativecommons.org/licenses/by/4.0/"), "CC BY")
        self.assertEqual(normalize_license("https://creativecommons.org/licenses/by-sa/4.0/"), "CC BY-SA")
        self.assertEqual(normalize_license("CC BY-SA 4.0"), "CC BY-SA")
        self.assertEqual(normalize_license("CC BY 4.0"), "CC BY")
        self.assertEqual(normalize_license("Creative Commons Attribution 4.0 International"), "CC BY")
        self.assertEqual(normalize_license("https://creativecommons.org/publicdomain/zero/1.0/"), "CC0/Public Domain")
        self.assertEqual(normalize_license("Public Domain"), "Public Domain")
        self.assertEqual(normalize_license("public-domain"), "Public Domain")
        self.assertEqual(normalize_license("https://creativecommons.org/publicdomain/zero/1.0/"), "CC0/Public Domain")

    def test_rejects_unknown_or_restrictive_licenses(self):
        for value in ("", None, "All rights reserved", "CC BY-NC 4.0", "CC BY-ND 4.0", "unknown"):
            with self.subTest(value=value):
                self.assertEqual(normalize_license(value), "")

    @patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"})
    @patch("scripts.online_visual_sources.requests.get")
    def test_youtube_discovery_uses_official_cc_filter_and_never_downloads(self, get):
        response = Mock()
        response.json.return_value = {"items": [{"id": {"videoId": "abc123"}, "snippet": {"title": "Temple footage", "channelTitle": "Creator"}}]}
        response.raise_for_status.return_value = None
        get.return_value = response
        results = discover_youtube_creative_commons("temple aarti")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["page_url"], "https://www.youtube.com/watch?v=abc123")
        self.assertFalse(results[0]["downloaded"])
        self.assertEqual(get.call_args.kwargs["params"]["videoLicense"], "creativeCommon")
        self.assertEqual(get.call_args.kwargs["params"]["type"], "video")

    @patch.dict(os.environ, {}, clear=True)
    def test_youtube_discovery_skips_without_api_key(self):
        self.assertEqual(discover_youtube_creative_commons("Krishna temple"), [])


if __name__ == "__main__":
    unittest.main()
