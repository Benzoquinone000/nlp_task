# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# This file is part of MediaCrawler project.
# Repository: https://github.com/NanmiCoder/MediaCrawler/blob/main/media_platform/douyin/login.py
# GitHub: https://github.com/NanmiCoder
# Licensed under NON-COMMERCIAL LEARNING LICENSE 1.1
#

# 声明：本代码仅供学习和研究目的使用。使用者应遵守以下原则：
# 1. 不得用于任何商业用途。
# 2. 使用时应遵守目标平台的使用条款和robots.txt规则。
# 3. 不得进行大规模爬取或对平台造成运营干扰。
# 4. 应合理控制请求频率，避免给目标平台带来不必要的负担。
# 5. 不得用于任何非法或不当的用途。
#
# 详细许可条款请参阅项目根目录下的LICENSE文件。
# 使用本代码即表示您同意遵守上述原则和LICENSE中的所有条款。


import asyncio
import functools
import os
from pathlib import Path
from typing import Optional

from playwright.async_api import BrowserContext, Error as PlaywrightError, Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

import config
from base.base_crawler import AbstractLogin
from tools import utils

from .help import has_douyin_auth_cookie


class DouYinLogin(AbstractLogin):

    def __init__(self,
                 login_type: str,
                 browser_context: BrowserContext, # type: ignore
                 context_page: Page, # type: ignore
                 cookie_str: Optional[str] = ""
                 ):
        self.login_type = login_type
        self.browser_context = browser_context
        self.context_page = context_page
        self.cookie_str = cookie_str

    async def begin(self):
        """Start Douyin login with a cookie or QR code."""

        if self.login_type == "cookie":
            await self.login_by_cookies()
            await self._reload_with_retry()
        elif self.login_type == "qrcode":
            await self._wait_for_interstitial_verification()
            if not await self._has_login_state():
                await self.popup_login_dialog()
            if not await self._has_login_state():
                await self.login_by_qrcode()
        else:
            raise ValueError("[DouYinLogin.begin] Invalid login type; supported: qrcode, cookie")

        await asyncio.sleep(2)

        utils.logger.info(f"[DouYinLogin.begin] login finished then check login state ...")
        if not await self.check_login_state():
            raise RuntimeError("Douyin login failed")

        wait_redirect_seconds = 2
        utils.logger.info(f"[DouYinLogin.begin] Login successful then wait for {wait_redirect_seconds} seconds redirect ...")
        await asyncio.sleep(wait_redirect_seconds)

    async def _reload_with_retry(self) -> None:
        last_error: Optional[Exception] = None
        retryable_status_codes = {408, 425, 429, 500, 502, 503, 504}
        max_attempts = max(1, config.PAGE_LOAD_MAX_RETRIES)

        for attempt in range(max_attempts):
            try:
                response = await self.context_page.reload(
                    wait_until="domcontentloaded",
                    timeout=config.PAGE_LOAD_TIMEOUT_MS,
                )
                if response and response.status in retryable_status_codes:
                    raise RuntimeError(f"reload returned HTTP {response.status}")
                return
            except (PlaywrightError, RuntimeError) as exc:
                last_error = exc
                if attempt == max_attempts - 1:
                    break
                delay = min(2 ** attempt, 5)
                utils.logger.warning(
                    f"[DouYinLogin] page reload failed, retry in {delay}s: {exc}"
                )
                await asyncio.sleep(delay)

        raise RuntimeError(f"Douyin page reload failed: {last_error}") from last_error

    async def _save_diagnostic_screenshot(self, filename: str) -> Path:
        output_path = Path(os.getenv("QR_CODE_OUTPUT_PATH", "data/douyin_login_qrcode.png"))
        screenshot_path = output_path.with_name(filename)
        screenshot_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            await self.context_page.screenshot(path=str(screenshot_path), full_page=False)
        except PlaywrightError as exc:
            utils.logger.warning(f"[DouYinLogin] failed to save diagnostic screenshot: {exc}")
        return screenshot_path

    def _is_headless(self) -> bool:
        return config.CDP_HEADLESS if config.ENABLE_CDP_MODE else config.HEADLESS

    async def _is_interstitial_verification(self) -> bool:
        return "验证码中间页" in await self.context_page.title()

    async def _wait_for_interstitial_verification(self) -> None:
        if not await self._is_interstitial_verification():
            return

        screenshot_path = await self._save_diagnostic_screenshot(
            "douyin_verification.png"
        )
        if self._is_headless():
            raise RuntimeError(
                "Douyin requires interactive verification in the headless browser. "
                f"Use visible browser login instead. Screenshot: {screenshot_path}"
            )

        utils.logger.warning(
            "[DouYinLogin] 检测到交互验证码，请打开登录浏览器并手动完成验证"
        )
        for _ in range(max(1, config.LOGIN_TIMEOUT_SEC)):
            await asyncio.sleep(1)
            if not await self._is_interstitial_verification():
                utils.logger.info("[DouYinLogin] 交互验证已完成")
                return

        raise RuntimeError(
            "Douyin interactive verification timed out. "
            f"Screenshot: {screenshot_path}"
        )

    async def _has_login_state(self) -> bool:
        current_cookie = await self.browser_context.cookies()
        _, cookie_dict = utils.convert_cookies(current_cookie)

        for page in self.browser_context.pages:
            try:
                local_storage = await page.evaluate("() => window.localStorage")
                if local_storage.get("HasUserLogin", "") == "1":
                    return True
            except Exception:
                await asyncio.sleep(0.1)

        return has_douyin_auth_cookie(cookie_dict)

    async def check_login_state(self) -> bool:
        """Wait until the browser profile contains a valid Douyin login state."""
        for _ in range(max(1, config.LOGIN_TIMEOUT_SEC)):
            if await self._has_login_state():
                return True
            if self.login_type == "qrcode" and await self._is_interstitial_verification():
                await self._wait_for_interstitial_verification()
                continue
            await asyncio.sleep(1)
        return False

    async def popup_login_dialog(self):
        """If the login dialog box does not pop up automatically, we will manually click the login button"""
        dialog_selector = "#login-panel-new"
        try:
            await self.context_page.wait_for_selector(dialog_selector, timeout=3000)
            return
        except PlaywrightTimeoutError:
            pass

        button_selectors = (
            "[data-e2e='login-button']",
            "button:has-text('登录')",
            "p:text-is('登录')",
        )
        for selector in button_selectors:
            locator = self.context_page.locator(selector)
            for index in range(min(await locator.count(), 3)):
                candidate = locator.nth(index)
                if not await candidate.is_visible():
                    continue
                try:
                    await candidate.click(timeout=5000)
                    await self.context_page.wait_for_selector(
                        dialog_selector, timeout=5000
                    )
                    return
                except PlaywrightError:
                    continue

        if not self._is_headless():
            utils.logger.info(
                "[DouYinLogin] 请在登录浏览器中打开登录面板并完成登录"
            )
            qrcode_selector = "#animate_qrcode_container img"
            for _ in range(max(1, config.LOGIN_TIMEOUT_SEC * 2)):
                if await self._has_login_state():
                    return
                if await self.context_page.locator(dialog_selector).is_visible():
                    return
                if await self.context_page.locator(qrcode_selector).is_visible():
                    return
                await asyncio.sleep(0.5)

        screenshot_path = await self._save_diagnostic_screenshot(
            "douyin_login_unavailable.png"
        )
        raise RuntimeError(
            "Douyin login entry is unavailable. "
            f"Screenshot: {screenshot_path}"
        )

    async def login_by_qrcode(self):
        utils.logger.info("[DouYinLogin.login_by_qrcode] Begin login douyin by qrcode...")
        base64_qrcode_img = ""
        for selector in (
            "#animate_qrcode_container img",
            "[class*='qrcode'] img",
            "[class*='qr-code'] img",
        ):
            base64_qrcode_img = await utils.find_login_qrcode(
                self.context_page,
                selector=selector,
                timeout_ms=3000,
            )
            if base64_qrcode_img:
                break

        if not base64_qrcode_img:
            if not self._is_headless():
                utils.logger.info(
                    "[DouYinLogin] 未识别到二维码元素，请在登录浏览器中直接完成登录"
                )
                return
            raise RuntimeError("Douyin login QR code was not found")

        output_path = os.getenv(
            "QR_CODE_OUTPUT_PATH", "data/douyin_login_qrcode.png"
        )
        partial_show_qrcode = functools.partial(
            utils.show_qrcode, base64_qrcode_img, output_path
        )
        await asyncio.get_running_loop().run_in_executor(
            executor=None, func=partial_show_qrcode
        )
        await asyncio.sleep(2)

    async def login_by_cookies(self):
        utils.logger.info("[DouYinLogin.login_by_cookies] Begin login douyin by cookie ...")
        cookie_dict = utils.convert_str_cookie_to_dict(self.cookie_str)
        if not cookie_dict:
            raise ValueError("Cookie login requires a non-empty cookie string")
        cookies = [
            {
                'name': key,
                'value': value,
                'domain': ".douyin.com",
                'path': "/"
            }
            for key, value in cookie_dict.items()
        ]
        await self.browser_context.add_cookies(cookies)
