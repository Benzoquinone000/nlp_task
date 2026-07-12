import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from media_platform.douyin.login import DouYinLogin


class DouyinLoginTests(unittest.IsolatedAsyncioTestCase):
    async def test_cookie_login_does_not_open_login_dialog(self):
        browser_context = AsyncMock()
        page = AsyncMock()
        login = DouYinLogin(
            login_type="cookie",
            browser_context=browser_context,
            context_page=page,
            cookie_str="LOGIN_STATUS=1; token=value=with=equals",
        )
        login.popup_login_dialog = AsyncMock()
        login.check_login_state = AsyncMock(return_value=True)

        with patch("media_platform.douyin.login.asyncio.sleep", new=AsyncMock()):
            await login.begin()

        login.popup_login_dialog.assert_not_awaited()
        page.reload.assert_awaited_once()
        browser_context.add_cookies.assert_awaited_once()
        cookies = browser_context.add_cookies.await_args.args[0]
        self.assertEqual(cookies[1]["value"], "value=with=equals")

    async def test_qrcode_headless_interstitial_saves_diagnostic_and_fails_fast(self):
        browser_context = AsyncMock()
        page = AsyncMock()
        page.title = AsyncMock(return_value="验证码中间页")
        page.screenshot = AsyncMock()
        login = DouYinLogin("qrcode", browser_context, page)

        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "douyin_login_qrcode.png"
            with patch.dict(
                "media_platform.douyin.login.os.environ",
                {"QR_CODE_OUTPUT_PATH": str(output_path)},
            ):
                with patch("media_platform.douyin.login.config.ENABLE_CDP_MODE", True):
                    with patch("media_platform.douyin.login.config.CDP_HEADLESS", True):
                        with self.assertRaisesRegex(RuntimeError, "interactive verification"):
                            await login._wait_for_interstitial_verification()

        page.screenshot.assert_awaited_once()

    async def test_qrcode_visible_interstitial_waits_for_manual_verification(self):
        browser_context = AsyncMock()
        page = AsyncMock()
        page.title = AsyncMock(side_effect=["验证码中间页", "抖音"])
        page.screenshot = AsyncMock()
        login = DouYinLogin("qrcode", browser_context, page)

        with patch("media_platform.douyin.login.config.ENABLE_CDP_MODE", True):
            with patch("media_platform.douyin.login.config.CDP_HEADLESS", False):
                with patch("media_platform.douyin.login.asyncio.sleep", new=AsyncMock()):
                    await login._wait_for_interstitial_verification()

        page.screenshot.assert_awaited_once()

    async def test_cookie_login_does_not_check_qrcode_interstitial(self):
        browser_context = AsyncMock()
        page = AsyncMock()
        login = DouYinLogin("cookie", browser_context, page, "sessionid=active")
        login.check_login_state = AsyncMock(return_value=True)
        login._wait_for_interstitial_verification = AsyncMock()

        with patch("media_platform.douyin.login.asyncio.sleep", new=AsyncMock()):
            await login.begin()

        login._wait_for_interstitial_verification.assert_not_awaited()

    async def test_qrcode_reuses_persisted_login_state(self):
        browser_context = AsyncMock()
        page = AsyncMock()
        login = DouYinLogin("qrcode", browser_context, page)
        login._wait_for_interstitial_verification = AsyncMock()
        login._has_login_state = AsyncMock(return_value=True)
        login.popup_login_dialog = AsyncMock()
        login.login_by_qrcode = AsyncMock()
        login.check_login_state = AsyncMock(return_value=True)

        with patch("media_platform.douyin.login.asyncio.sleep", new=AsyncMock()):
            await login.begin()

        login.popup_login_dialog.assert_not_awaited()
        login.login_by_qrcode.assert_not_awaited()

    async def test_cookie_reload_retries_transient_status(self):
        browser_context = AsyncMock()
        page = AsyncMock()
        page.reload = AsyncMock(
            side_effect=[SimpleNamespace(status=503), SimpleNamespace(status=200)]
        )
        login = DouYinLogin("cookie", browser_context, page, "LOGIN_STATUS=1")
        login.check_login_state = AsyncMock(return_value=True)

        with patch("media_platform.douyin.login.asyncio.sleep", new=AsyncMock()):
            await login.begin()

        self.assertEqual(page.reload.await_count, 2)
