from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from playwright.async_api import BrowserContext

import config
from tools import utils

from .help import has_douyin_auth_cookie


def _state_path() -> Path:
    return Path(
        os.getenv(
            "DOUYIN_LOGIN_STATE_PATH",
            "browser_data/douyin_login_state.json",
        )
    )


def _valid_cookies(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [
        cookie
        for cookie in value
        if isinstance(cookie, dict)
        and all(
            cookie.get(field) is not None
            for field in ("name", "value", "domain", "path")
        )
    ]


async def restore_login_state(browser_context: BrowserContext) -> bool:
    if not config.SAVE_LOGIN_STATE:
        return False

    path = _state_path()
    if not path.is_file():
        return False

    try:
        cookies = _valid_cookies(json.loads(path.read_text(encoding="utf-8")))
        if not cookies:
            raise ValueError("login state does not contain cookies")
        await browser_context.add_cookies(cookies)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        utils.logger.warning(f"[DouYinBrowserState] ignoring invalid login state: {exc}")
        return False

    utils.logger.info(f"[DouYinBrowserState] restored {len(cookies)} cookies")
    return True


async def save_login_state(browser_context: BrowserContext) -> bool:
    if not config.SAVE_LOGIN_STATE:
        return False

    cookies = await browser_context.cookies()
    cookie_dict = {
        str(cookie.get("name", "")): str(cookie.get("value", ""))
        for cookie in cookies
    }
    if not has_douyin_auth_cookie(cookie_dict):
        return False

    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(f"{path.suffix}.tmp")
    temporary_path.write_text(
        json.dumps(cookies, ensure_ascii=True, separators=(",", ":")),
        encoding="utf-8",
    )
    temporary_path.replace(path)
    utils.logger.info(f"[DouYinBrowserState] saved {len(cookies)} cookies")
    return True
