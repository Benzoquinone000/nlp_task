import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from media_platform.douyin.browser_state import restore_login_state, save_login_state


class DouyinBrowserStateTests(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_cookies_are_saved_and_restored(self):
        cookies = [
            {
                "name": "sessionid",
                "value": "active",
                "domain": ".douyin.com",
                "path": "/",
                "expires": -1,
                "httpOnly": True,
                "secure": True,
                "sameSite": "Lax",
            }
        ]
        source_context = AsyncMock()
        source_context.cookies = AsyncMock(return_value=cookies)
        target_context = AsyncMock()

        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            with patch.dict(
                "media_platform.douyin.browser_state.os.environ",
                {"DOUYIN_LOGIN_STATE_PATH": str(state_path)},
            ):
                self.assertTrue(await save_login_state(source_context))
                self.assertTrue(await restore_login_state(target_context))

        target_context.add_cookies.assert_awaited_once_with(cookies)

    async def test_unauthenticated_cookies_are_not_saved(self):
        browser_context = AsyncMock()
        browser_context.cookies = AsyncMock(
            return_value=[
                {
                    "name": "ttwid",
                    "value": "anonymous",
                    "domain": ".douyin.com",
                    "path": "/",
                }
            ]
        )

        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "state.json"
            with patch.dict(
                "media_platform.douyin.browser_state.os.environ",
                {"DOUYIN_LOGIN_STATE_PATH": str(state_path)},
            ):
                self.assertFalse(await save_login_state(browser_context))
                self.assertFalse(state_path.exists())


if __name__ == "__main__":
    unittest.main()
