"""Offline tests for Canva finishing account fallback."""
import unittest

from scripts.canva_asset_bridge import run_with_account_fallback


class CanvaAssetBridgeFailoverTests(unittest.TestCase):
    def test_second_account_is_used_when_primary_upload_fails(self):
        calls = []

        def fake_upload(path, name, *, token):
            calls.append(token)
            if token == "primary":
                raise RuntimeError("quota or authorization failure")
            return {"id": "asset-secondary"}

        result, account, token = run_with_account_fallback(
            fake_upload,
            [("Account 1", "primary"), ("Account 2", "secondary")],
            "test upload",
            "/tmp/test.jpg",
            "test asset",
        )

        self.assertEqual(result["id"], "asset-secondary")
        self.assertEqual(account, "Account 2")
        self.assertEqual(token, "secondary")
        self.assertEqual(calls, ["primary", "secondary"])

    def test_finishing_reports_failure_when_both_accounts_fail(self):
        def fake_upload(path, name, *, token):
            raise RuntimeError("unavailable")

        with self.assertRaisesRegex(RuntimeError, "all configured accounts"):
            run_with_account_fallback(
                fake_upload,
                [("Account 1", "primary"), ("Account 2", "secondary")],
                "test upload",
                "/tmp/test.jpg",
                "test asset",
            )


if __name__ == "__main__":
    unittest.main()
