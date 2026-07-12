import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from web_app import ApiError, CrawlManager, CrawlRequest, resolve_data_file


class CrawlRequestTests(unittest.TestCase):
    def test_cookie_is_passed_only_through_environment(self):
        secret = "sessionid=abc; sid_guard=def"
        request = CrawlRequest.from_payload(
            {
                "mode": "search",
                "target": "人工智能",
                "login_type": "cookie",
                "cookie": secret,
                "comments": True,
                "sub_comments": True,
                "headless": True,
                "storage": "json",
                "start_page": 2,
            }
        )

        self.assertNotIn(secret, " ".join(request.command()))
        self.assertEqual(request.environment()["DOUYIN_COOKIE"], secret)
        self.assertNotIn("cookie", request.public_config())
        self.assertIn("--keywords", request.command())
        self.assertIn("2", request.command())

    def test_sub_comments_are_disabled_without_comments(self):
        with patch.dict(os.environ, {"DOUYIN_COOKIE": "sessionid=test"}):
            request = CrawlRequest.from_payload(
                {
                    "mode": "detail",
                    "target": "7602558393986944265",
                    "login_type": "cookie",
                    "comments": False,
                    "sub_comments": True,
                }
            )

        self.assertFalse(request.comments)
        self.assertFalse(request.sub_comments)

    def test_qrcode_login_ignores_ambient_cookie(self):
        with patch.dict(os.environ, {"DOUYIN_COOKIE": "sessionid=ambient"}):
            request = CrawlRequest.from_payload(
                {
                    "mode": "search",
                    "target": "人工智能",
                    "login_type": "qrcode",
                }
            )

        self.assertEqual(request.cookie, "")
        self.assertNotIn("DOUYIN_COOKIE", request.environment())
        self.assertFalse(request.headless)

    def test_data_path_cannot_escape_data_directory(self):
        with self.assertRaises(ApiError):
            resolve_data_file("../pyproject.toml")

    def test_login_state_reset_removes_saved_profiles(self):
        with tempfile.TemporaryDirectory() as directory:
            browser_data = Path(directory)
            (browser_data / "douyin_login_state.json").write_text("[]")
            (browser_data / "cdp_dy_user_data_dir").mkdir()
            with patch("web_app.BROWSER_DATA_ROOT", browser_data):
                CrawlManager().reset_login_state()

            self.assertFalse((browser_data / "douyin_login_state.json").exists())
            self.assertFalse((browser_data / "cdp_dy_user_data_dir").exists())


if __name__ == "__main__":
    unittest.main()
