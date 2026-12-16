"""Offline tests for independent Canva OAuth account refresh and failover."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import refresh_canva_token as refresh


class Response:
    def __init__(self, status=200, payload=None, body=""):
        self.status_code = status
        self.payload = payload or {}
        self.text = body

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        return self.payload


class CanvaRefreshFailoverTests(unittest.TestCase):
    def test_second_account_uses_its_own_credentials_and_secret_name(self):
        response = Response(payload={
            "access_token": "access-two",
            "refresh_token": "rotated-two",
        })
        with patch.dict(os.environ, {
            "CANVA_CLIENT_ID_2": "client-two",
            "CANVA_CLIENT_SECRET_2": "secret-two",
            "CANVA_REFRESH_TOKEN_2": "refresh-two",
        }, clear=True), patch.object(refresh.requests, "post", return_value=response) as post, patch.object(
            refresh, "save_refresh_token"
        ) as save:
            access = refresh._refresh_account(2, "github-pat", "rahul4128/long-video")

        self.assertEqual(access, "access-two")
        self.assertEqual(post.call_args.kwargs["auth"], ("client-two", "secret-two"))
        self.assertEqual(post.call_args.kwargs["data"]["refresh_token"], "refresh-two")
        save.assert_called_once_with(
            "rahul4128/long-video", "github-pat", "rotated-two", "CANVA_REFRESH_TOKEN_2"
        )

    def test_account_one_invalid_grant_falls_back_to_account_two(self):
        responses = [
            Response(400, {"error": "invalid_grant", "error_description": "expired"}),
            Response(payload={"access_token": "access-two", "refresh_token": "rotated-two"}),
        ]
        with tempfile.TemporaryDirectory() as root:
            env_file = str(Path(root) / "github_env")
            Path(env_file).touch()
            environment = {
                "CANVA_CLIENT_ID": "client-one",
                "CANVA_CLIENT_SECRET": "secret-one",
                "CANVA_REFRESH_TOKEN": "refresh-one",
                "CANVA_CLIENT_ID_2": "client-two",
                "CANVA_CLIENT_SECRET_2": "secret-two",
                "CANVA_REFRESH_TOKEN_2": "refresh-two",
                "REPO_SECRETS_TOKEN": "github-pat",
                "GITHUB_REPOSITORY": "rahul4128/long-video",
                "GITHUB_ENV": env_file,
            }
            with patch.dict(os.environ, environment, clear=True), patch.object(
                refresh, "get_github_public_key", return_value=(b"x" * 32, "key-id")
            ), patch.object(refresh.requests, "post", side_effect=responses) as post, patch.object(
                refresh, "save_refresh_token"
            ) as save:
                refresh.main()

            restored = Path(env_file).read_text()
            self.assertIn("CANVA_ACCESS_TOKEN_2=access-two", restored)
            self.assertNotIn("CANVA_ACCESS_TOKEN=access-one", restored)
            self.assertEqual(post.call_count, 2)
            save.assert_called_once_with(
                "rahul4128/long-video", "github-pat", "rotated-two", "CANVA_REFRESH_TOKEN_2"
            )

    def test_refresh_token_writeback_failure_is_fatal(self):
        response = Response(payload={
            "access_token": "access-one",
            "refresh_token": "rotated-one",
        })
        with patch.dict(os.environ, {
            "CANVA_CLIENT_ID": "client-one",
            "CANVA_CLIENT_SECRET": "secret-one",
            "CANVA_REFRESH_TOKEN": "refresh-one",
        }, clear=True), patch.object(refresh.requests, "post", return_value=response), patch.object(
            refresh, "save_refresh_token",
            side_effect=refresh.RefreshTokenPersistenceError("GitHub write failed"),
        ):
            with self.assertRaises(refresh.RefreshTokenPersistenceError):
                refresh._refresh_account(1, "github-pat", "rahul4128/long-video")


if __name__ == "__main__":
    unittest.main()
