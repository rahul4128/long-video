import unittest
from scripts.online_visual_sources import normalize_license


class OnlineVisualSourceLicenseTests(unittest.TestCase):
    def test_accepts_explicit_permissive_licenses(self):
        self.assertEqual(normalize_license("https://creativecommons.org/licenses/by/4.0/"), "CC BY")
        self.assertEqual(normalize_license("https://creativecommons.org/licenses/by-sa/4.0/"), "CC BY-SA")
        self.assertEqual(normalize_license("CC BY-SA 4.0"), "CC BY-SA")
        self.assertEqual(normalize_license("CC BY 4.0"), "CC BY")
        self.assertEqual(normalize_license("Creative Commons Attribution 4.0 International"), "CC BY")
        self.assertEqual(normalize_license("https://creativecommons.org/publicdomain/zero/1.0/"), "CC0/Public Domain")
        self.assertEqual(normalize_license("Public Domain"), "Public Domain")

    def test_rejects_unknown_or_restrictive_licenses(self):
        for value in ("", None, "All rights reserved", "CC BY-NC 4.0", "CC BY-ND 4.0", "unknown"):
            with self.subTest(value=value):
                self.assertEqual(normalize_license(value), "")


if __name__ == "__main__":
    unittest.main()
