# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# This file is part of MediaCrawler project.
# Repository: https://github.com/NanmiCoder/MediaCrawler/blob/main/media_platform/douyin/core.py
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
import os
import random
from typing import Any, Dict, List, Optional, Tuple

from playwright.async_api import (
    BrowserContext,
    BrowserType,
    Page,
    Playwright,
    Error as PlaywrightError,
    async_playwright,
)

import config
from base.base_crawler import AbstractCrawler
from proxy.proxy_ip_pool import IpInfoModel, create_ip_pool
from store import douyin as douyin_store
from tools import utils
from tools.cdp_browser import CDPBrowserManager
from tools.checkpoint import CrawlCheckpoint
from var import crawler_type_var, source_keyword_var

from .browser_state import restore_login_state, save_login_state
from .client import DouYinClient
from .exception import DataFetchError
from .field import PublishTimeType
from .help import parse_video_info_from_url, parse_creator_info_from_url
from .login import DouYinLogin


class DouYinCrawler(AbstractCrawler):
    context_page: Page
    dy_client: DouYinClient
    browser_context: BrowserContext
    cdp_manager: Optional[CDPBrowserManager]

    def __init__(self) -> None:
        self.index_url = "https://www.douyin.com"
        self.cdp_manager = None
        self.ip_proxy_pool = None  # 代理IP池，用于代理自动刷新
        self.checkpoint: Optional[CrawlCheckpoint] = None

    def _create_checkpoint(self) -> CrawlCheckpoint:
        signature = {
            "mode": config.CRAWLER_TYPE,
            "keywords": config.KEYWORDS,
            "start_page": config.START_PAGE,
            "max_notes": config.CRAWLER_MAX_NOTES_COUNT,
            "specified_ids": sorted(config.DY_SPECIFIED_ID_LIST),
            "creator_ids": sorted(config.DY_CREATOR_ID_LIST),
            "comments": config.ENABLE_GET_COMMENTS,
            "sub_comments": config.ENABLE_GET_SUB_COMMENTS,
            "max_comments": config.CRAWLER_MAX_COMMENTS_COUNT_SINGLENOTES,
        }
        return CrawlCheckpoint(
            mode=config.CRAWLER_TYPE,
            signature=signature,
            directory=config.CHECKPOINT_DIR,
            enabled=config.ENABLE_CHECKPOINT,
        )

    async def _goto_with_retry(self, url: str) -> None:
        last_error: Optional[Exception] = None
        retryable_status_codes = {408, 425, 429, 500, 502, 503, 504}
        max_attempts = max(1, config.PAGE_LOAD_MAX_RETRIES)
        for attempt in range(max_attempts):
            try:
                response = await self.context_page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=config.PAGE_LOAD_TIMEOUT_MS,
                )
                if response and response.status in retryable_status_codes:
                    raise RuntimeError(f"page load returned HTTP {response.status}")
                return
            except (PlaywrightError, RuntimeError) as exc:
                last_error = exc
                if attempt == max_attempts - 1:
                    break
                delay = min(2 ** attempt, 5)
                utils.logger.warning(
                    f"[DouYinCrawler] page load failed, retry in {delay}s: {exc}"
                )
                await asyncio.sleep(delay)
        raise RuntimeError(f"Failed to load {url}: {last_error}") from last_error

    async def start(self) -> None:
        self.checkpoint = self._create_checkpoint()
        playwright_proxy_format, httpx_proxy_format = None, None
        if config.ENABLE_IP_PROXY:
            self.ip_proxy_pool = await create_ip_pool(config.IP_PROXY_POOL_COUNT, enable_validate_ip=True)
            ip_proxy_info: IpInfoModel = await self.ip_proxy_pool.get_proxy()
            playwright_proxy_format, httpx_proxy_format = utils.format_proxy_info(ip_proxy_info)

        async with async_playwright() as playwright:
            # 根据配置选择启动模式
            if config.ENABLE_CDP_MODE:
                utils.logger.info("[DouYinCrawler] 使用CDP模式启动浏览器")
                self.browser_context = await self.launch_browser_with_cdp(
                    playwright,
                    playwright_proxy_format,
                    None,
                    headless=config.CDP_HEADLESS,
                )
            else:
                utils.logger.info("[DouYinCrawler] 使用标准模式启动浏览器")
                # Launch a browser context.
                chromium = playwright.chromium
                self.browser_context = await self.launch_browser(
                    chromium,
                    playwright_proxy_format,
                    user_agent=None,
                    headless=config.HEADLESS,
                )
                # stealth.min.js is a js script to prevent the website from detecting the crawler.
                await self.browser_context.add_init_script(path="libs/stealth.min.js")

            await restore_login_state(self.browser_context)
            self.context_page = await self.browser_context.new_page()
            await self._goto_with_retry(self.index_url)

            self.dy_client = await self.create_douyin_client(httpx_proxy_format)
            if not await self.dy_client.pong(browser_context=self.browser_context):
                login_obj = DouYinLogin(
                    login_type=config.LOGIN_TYPE,
                    browser_context=self.browser_context,
                    context_page=self.context_page,
                    cookie_str=config.COOKIES,
                )
                await login_obj.begin()
                await self.dy_client.update_cookies(browser_context=self.browser_context)
                await save_login_state(self.browser_context)
            crawler_type_var.set(config.CRAWLER_TYPE)
            if config.CRAWLER_TYPE == "search":
                # Search for notes and retrieve their comment information.
                await self.search()
            elif config.CRAWLER_TYPE == "detail":
                # Get the information and comments of the specified post
                await self.get_specified_awemes()
            elif config.CRAWLER_TYPE == "creator":
                # Get the information and comments of the specified creator
                await self.get_creators_and_videos()

            await save_login_state(self.browser_context)
            utils.logger.info("[DouYinCrawler.start] Douyin Crawler finished ...")

    async def search(self) -> None:
        utils.logger.info("[DouYinCrawler.search] Begin search douyin keywords")
        page_size = self.dy_client.SEARCH_PAGE_SIZE
        max_notes = max(1, config.CRAWLER_MAX_NOTES_COUNT)
        start_page = max(1, config.START_PAGE)
        all_keywords_succeeded = True

        for keyword in (item.strip() for item in config.KEYWORDS.split(",")):
            if not keyword:
                continue
            checkpoint_prefix = f"search:{keyword}"
            if self.checkpoint and self.checkpoint.get(
                f"{checkpoint_prefix}:completed", False
            ):
                continue

            source_keyword_var.set(keyword)
            utils.logger.info(f"[DouYinCrawler.search] Current keyword: {keyword}")
            restored_ids = (
                self.checkpoint.get(f"{checkpoint_prefix}:seen_ids", [])
                if self.checkpoint
                else []
            )
            aweme_list: List[str] = list(dict.fromkeys(restored_ids))
            seen_aweme_ids = set(aweme_list)
            saved_page = (
                self.checkpoint.get(f"{checkpoint_prefix}:next_page", start_page)
                if self.checkpoint
                else start_page
            )
            page = max(start_page, int(saved_page))
            dy_search_id = ""
            keyword_succeeded = True

            while len(aweme_list) < max_notes:
                try:
                    utils.logger.info(f"[DouYinCrawler.search] search douyin keyword: {keyword}, page: {page}")
                    posts_res = await self.dy_client.search_info_by_keyword(
                        keyword=keyword,
                        offset=(page - 1) * page_size,
                        publish_time=PublishTimeType(config.PUBLISH_TIME_TYPE),
                        search_id=dy_search_id,
                    )
                    posts = posts_res.get("data") or []
                    if not posts:
                        utils.logger.info(f"[DouYinCrawler.search] search douyin keyword: {keyword}, page: {page} is empty,{posts_res.get('data')}`")
                        if self.checkpoint:
                            self.checkpoint.set(
                                f"{checkpoint_prefix}:completed", True
                            )
                        break
                except DataFetchError as exc:
                    utils.logger.error(f"[DouYinCrawler.search] search douyin keyword: {keyword} failed: {exc}")
                    keyword_succeeded = False
                    all_keywords_succeeded = False
                    break

                dy_search_id = posts_res.get("extra", {}).get("logid", "")
                page_aweme_list: List[str] = []
                for post_item in posts:
                    aweme_info = post_item.get("aweme_info")
                    if not aweme_info:
                        mix_items = (post_item.get("aweme_mix_info") or {}).get("mix_items") or []
                        aweme_info = mix_items[0] if mix_items else None
                    if not isinstance(aweme_info, dict):
                        continue

                    aweme_id = str(aweme_info.get("aweme_id") or "")
                    if not aweme_id or aweme_id in seen_aweme_ids:
                        continue
                    seen_aweme_ids.add(aweme_id)
                    aweme_list.append(aweme_id)
                    page_aweme_list.append(aweme_id)
                    await douyin_store.update_douyin_aweme(aweme_item=aweme_info)
                    await self.get_aweme_media(aweme_item=aweme_info)
                    if len(aweme_list) >= max_notes:
                        break

                if not page_aweme_list:
                    utils.logger.warning(
                        f"[DouYinCrawler.search] no new videos on page {page}, stop pagination"
                    )
                    if self.checkpoint:
                        self.checkpoint.set(f"{checkpoint_prefix}:completed", True)
                    break
                failed_comment_ids = await self.batch_get_note_comments(
                    page_aweme_list
                )
                if failed_comment_ids:
                    keyword_succeeded = False
                    all_keywords_succeeded = False
                    break

                page += 1
                if self.checkpoint:
                    self.checkpoint.update(
                        {
                            f"{checkpoint_prefix}:next_page": page,
                            f"{checkpoint_prefix}:seen_ids": aweme_list,
                        }
                    )
                if len(aweme_list) < max_notes:
                    await asyncio.sleep(config.CRAWLER_MAX_SLEEP_SEC)

            if keyword_succeeded and len(aweme_list) >= max_notes:
                if self.checkpoint:
                    self.checkpoint.set(f"{checkpoint_prefix}:completed", True)
            utils.logger.info(f"[DouYinCrawler.search] keyword:{keyword}, aweme_list:{aweme_list}")

        if all_keywords_succeeded and self.checkpoint:
            self.checkpoint.clear()

    async def get_specified_awemes(self):
        """Get the information and comments of the specified post from URLs or IDs"""
        utils.logger.info("[DouYinCrawler.get_specified_awemes] Parsing video URLs...")
        aweme_id_list = []
        for video_url in config.DY_SPECIFIED_ID_LIST:
            try:
                video_info = parse_video_info_from_url(video_url)

                # 处理短链接
                if video_info.url_type == "short":
                    utils.logger.info(f"[DouYinCrawler.get_specified_awemes] Resolving short link: {video_url}")
                    resolved_url = await self.dy_client.resolve_short_url(video_url)
                    if resolved_url:
                        # 从解析后的URL中提取视频ID
                        video_info = parse_video_info_from_url(resolved_url)
                        utils.logger.info(f"[DouYinCrawler.get_specified_awemes] Short link resolved to aweme ID: {video_info.aweme_id}")
                    else:
                        utils.logger.error(f"[DouYinCrawler.get_specified_awemes] Failed to resolve short link: {video_url}")
                        continue

                if video_info.aweme_id and video_info.aweme_id not in aweme_id_list:
                    aweme_id_list.append(video_info.aweme_id)
                utils.logger.info(f"[DouYinCrawler.get_specified_awemes] Parsed aweme ID: {video_info.aweme_id} from {video_url}")
            except ValueError as e:
                utils.logger.error(f"[DouYinCrawler.get_specified_awemes] Failed to parse video URL: {e}")
                continue

        completed_ids = set(
            self.checkpoint.get("detail:completed_ids", [])
            if self.checkpoint
            else []
        )
        pending_ids = [
            aweme_id for aweme_id in aweme_id_list if aweme_id not in completed_ids
        ]
        semaphore = asyncio.Semaphore(config.MAX_CONCURRENCY_NUM)
        results = await asyncio.gather(
            *(
                self._process_specified_aweme(aweme_id, semaphore)
                for aweme_id in pending_ids
            ),
            return_exceptions=True,
        )

        for aweme_id, result in zip(pending_ids, results):
            if result is True:
                completed_ids.add(aweme_id)
                if self.checkpoint:
                    self.checkpoint.set(
                        "detail:completed_ids", sorted(completed_ids)
                    )
            else:
                utils.logger.error(
                    f"[DouYinCrawler.get_specified_awemes] aweme {aweme_id} incomplete: {result}"
                )

        if set(aweme_id_list).issubset(completed_ids) and self.checkpoint:
            self.checkpoint.clear()

    async def _process_specified_aweme(
        self, aweme_id: str, semaphore: asyncio.Semaphore
    ) -> bool:
        aweme_detail = await self.get_aweme_detail(aweme_id, semaphore)
        if not aweme_detail:
            return False

        await douyin_store.update_douyin_aweme(aweme_item=aweme_detail)
        await self.get_aweme_media(aweme_item=aweme_detail)
        if config.ENABLE_GET_COMMENTS:
            await self.get_comments(aweme_id, semaphore)
        return True

    async def get_aweme_detail(self, aweme_id: str, semaphore: asyncio.Semaphore) -> Any:
        """Get note detail"""
        async with semaphore:
            try:
                result = await self.dy_client.get_video_by_id(aweme_id)
                # Sleep after fetching aweme detail
                await asyncio.sleep(config.CRAWLER_MAX_SLEEP_SEC)
                utils.logger.info(f"[DouYinCrawler.get_aweme_detail] Sleeping for {config.CRAWLER_MAX_SLEEP_SEC} seconds after fetching aweme {aweme_id}")
                return result
            except DataFetchError as ex:
                utils.logger.error(f"[DouYinCrawler.get_aweme_detail] Get aweme detail error: {ex}")
                return None
            except KeyError as ex:
                utils.logger.error(f"[DouYinCrawler.get_aweme_detail] have not fund note detail aweme_id:{aweme_id}, err: {ex}")
                return None
            except Exception as ex:
                utils.logger.error(
                    f"[DouYinCrawler.get_aweme_detail] unexpected error for {aweme_id}: {ex}"
                )
                return None

    async def batch_get_note_comments(self, aweme_list: List[str]) -> List[str]:
        """
        Batch get note comments
        """
        if not config.ENABLE_GET_COMMENTS:
            utils.logger.info(f"[DouYinCrawler.batch_get_note_comments] Crawling comment mode is not enabled")
            return []

        aweme_ids = [str(aweme_id) for aweme_id in aweme_list if aweme_id]
        if not aweme_ids:
            return []

        semaphore = asyncio.Semaphore(config.MAX_CONCURRENCY_NUM)
        results = await asyncio.gather(
            *(self.get_comments(aweme_id, semaphore) for aweme_id in aweme_ids),
            return_exceptions=True,
        )
        failed_aweme_ids: List[str] = []
        for aweme_id, result in zip(aweme_ids, results):
            if isinstance(result, Exception):
                failed_aweme_ids.append(aweme_id)
                utils.logger.error(
                    f"[DouYinCrawler.batch_get_note_comments] aweme_id {aweme_id} failed: {result}"
                )
        return failed_aweme_ids

    async def get_comments(self, aweme_id: str, semaphore: asyncio.Semaphore) -> None:
        async with semaphore:
            crawl_interval = config.CRAWLER_MAX_SLEEP_SEC
            await self.dy_client.get_aweme_all_comments(
                aweme_id=aweme_id,
                crawl_interval=crawl_interval,
                is_fetch_sub_comments=config.ENABLE_GET_SUB_COMMENTS,
                callback=douyin_store.batch_update_dy_aweme_comments,
                max_count=config.CRAWLER_MAX_COMMENTS_COUNT_SINGLENOTES,
            )
            utils.logger.info(
                f"[DouYinCrawler.get_comments] aweme_id: {aweme_id} comments collected"
            )

    async def get_creators_and_videos(self) -> None:
        """
        Get the information and videos of the specified creator from URLs or IDs
        """
        utils.logger.info("[DouYinCrawler.get_creators_and_videos] Begin get douyin creators")
        utils.logger.info("[DouYinCrawler.get_creators_and_videos] Parsing creator URLs...")

        completed_creator_ids = set(
            self.checkpoint.get("creator:completed_ids", [])
            if self.checkpoint
            else []
        )
        expected_creator_ids = set()
        all_creators_succeeded = True

        for creator_url in config.DY_CREATOR_ID_LIST:
            try:
                creator_info_parsed = parse_creator_info_from_url(creator_url)
                user_id = creator_info_parsed.sec_user_id
                expected_creator_ids.add(user_id)
                utils.logger.info(f"[DouYinCrawler.get_creators_and_videos] Parsed sec_user_id: {user_id} from {creator_url}")
            except ValueError as e:
                utils.logger.error(f"[DouYinCrawler.get_creators_and_videos] Failed to parse creator URL: {e}")
                continue

            if user_id in completed_creator_ids:
                continue

            try:
                creator_info: Dict = await self.dy_client.get_user_info(user_id)
                if creator_info:
                    await douyin_store.save_creator(user_id, creator=creator_info)

                all_video_list = await self.dy_client.get_all_user_aweme_posts(
                    sec_user_id=user_id,
                    callback=self.fetch_creator_video_detail,
                    crawl_interval=config.CRAWLER_MAX_SLEEP_SEC,
                )
                video_ids = list(
                    dict.fromkeys(
                        video_item.get("aweme_id")
                        for video_item in all_video_list
                        if video_item.get("aweme_id")
                    )
                )
                failed_comment_ids = await self.batch_get_note_comments(video_ids)
                if failed_comment_ids:
                    raise DataFetchError(
                        f"comments failed for {len(failed_comment_ids)} videos"
                    )

                completed_creator_ids.add(user_id)
                if self.checkpoint:
                    self.checkpoint.set(
                        "creator:completed_ids", sorted(completed_creator_ids)
                    )
            except Exception as exc:
                all_creators_succeeded = False
                utils.logger.error(
                    f"[DouYinCrawler.get_creators_and_videos] creator {user_id} failed: {exc}"
                )

        if (
            all_creators_succeeded
            and expected_creator_ids.issubset(completed_creator_ids)
            and self.checkpoint
        ):
            self.checkpoint.clear()

    async def fetch_creator_video_detail(self, video_list: List[Dict]):
        """
        Concurrently obtain the specified post list and save the data
        """
        semaphore = asyncio.Semaphore(config.MAX_CONCURRENCY_NUM)
        video_ids = [
            post_item.get("aweme_id")
            for post_item in video_list
            if post_item.get("aweme_id")
        ]
        note_details = await asyncio.gather(
            *(self.get_aweme_detail(aweme_id, semaphore) for aweme_id in video_ids),
            return_exceptions=True,
        )
        failed_video_ids = []
        for aweme_id, aweme_item in zip(video_ids, note_details):
            if isinstance(aweme_item, Exception):
                failed_video_ids.append(aweme_id)
                utils.logger.error(
                    f"[DouYinCrawler.fetch_creator_video_detail] aweme {aweme_id} failed: {aweme_item}"
                )
            elif aweme_item is not None:
                await douyin_store.update_douyin_aweme(aweme_item=aweme_item)
                await self.get_aweme_media(aweme_item=aweme_item)
            else:
                failed_video_ids.append(aweme_id)

        if failed_video_ids:
            raise DataFetchError(
                f"video detail failed for {len(failed_video_ids)} videos"
            )

    async def create_douyin_client(self, httpx_proxy: Optional[str]) -> DouYinClient:
        """Create douyin client"""
        cookie_str, cookie_dict = utils.convert_cookies(await self.browser_context.cookies())  # type: ignore
        douyin_client = DouYinClient(
            timeout=config.REQUEST_TIMEOUT_SEC,
            proxy=httpx_proxy,
            headers={
                "User-Agent": await self.context_page.evaluate("() => navigator.userAgent"),
                "Cookie": cookie_str,
                "Host": "www.douyin.com",
                "Origin": "https://www.douyin.com/",
                "Referer": "https://www.douyin.com/",
                "Content-Type": "application/json;charset=UTF-8",
            },
            playwright_page=self.context_page,
            cookie_dict=cookie_dict,
            proxy_ip_pool=self.ip_proxy_pool,  # 传递代理池用于自动刷新
            max_retries=config.REQUEST_MAX_RETRIES,
            min_interval=config.REQUEST_MIN_INTERVAL_SEC,
            backoff_base=config.REQUEST_BACKOFF_BASE_SEC,
            backoff_max=config.REQUEST_BACKOFF_MAX_SEC,
        )
        return douyin_client

    async def launch_browser(
        self,
        chromium: BrowserType,
        playwright_proxy: Optional[Dict],
        user_agent: Optional[str],
        headless: bool = True,
    ) -> BrowserContext:
        """Launch browser and create browser context"""
        if config.SAVE_LOGIN_STATE:
            user_data_dir = os.path.join(os.getcwd(), "browser_data", config.USER_DATA_DIR % config.PLATFORM)  # type: ignore
            browser_context = await chromium.launch_persistent_context(
                user_data_dir=user_data_dir,
                accept_downloads=True,
                headless=headless,
                proxy=playwright_proxy,  # type: ignore
                viewport={
                    "width": 1920,
                    "height": 1080
                },
                user_agent=user_agent,
            )  # type: ignore
            return browser_context
        else:
            browser = await chromium.launch(headless=headless, proxy=playwright_proxy)  # type: ignore
            browser_context = await browser.new_context(viewport={"width": 1920, "height": 1080}, user_agent=user_agent)
            return browser_context

    async def launch_browser_with_cdp(
        self,
        playwright: Playwright,
        playwright_proxy: Optional[Dict],
        user_agent: Optional[str],
        headless: bool = True,
    ) -> BrowserContext:
        """
        使用CDP模式启动浏览器
        """
        try:
            self.cdp_manager = CDPBrowserManager()
            browser_context = await self.cdp_manager.launch_and_connect(
                playwright=playwright,
                playwright_proxy=playwright_proxy,
                user_agent=user_agent,
                headless=headless,
            )

            # 添加反检测脚本
            await self.cdp_manager.add_stealth_script()

            # 显示浏览器信息
            browser_info = await self.cdp_manager.get_browser_info()
            utils.logger.info(f"[DouYinCrawler] CDP浏览器信息: {browser_info}")

            return browser_context

        except Exception as e:
            utils.logger.error(f"[DouYinCrawler] CDP模式启动失败，回退到标准模式: {e}")
            # 回退到标准模式
            chromium = playwright.chromium
            return await self.launch_browser(chromium, playwright_proxy, user_agent, headless)

    async def close(self) -> None:
        """Close HTTP and browser resources."""
        client = getattr(self, "dy_client", None)
        if client is not None:
            try:
                await client.aclose()
            except Exception as exc:
                utils.logger.warning(f"[DouYinCrawler.close] HTTP client: {exc}")

        try:
            if self.cdp_manager:
                await self.cdp_manager.cleanup()
                self.cdp_manager = None
            else:
                browser_context = getattr(self, "browser_context", None)
                if browser_context is not None:
                    await browser_context.close()
        except Exception as exc:
            message = str(exc).lower()
            if "closed" not in message and "disconnected" not in message:
                utils.logger.warning(f"[DouYinCrawler.close] Browser: {exc}")

    async def get_aweme_media(self, aweme_item: Dict):
        """
        获取抖音媒体，自动判断媒体类型是短视频还是帖子图片并下载

        Args:
            aweme_item (Dict): 抖音作品详情
        """
        if not config.ENABLE_GET_MEIDAS:
            utils.logger.info(f"[DouYinCrawler.get_aweme_media] Crawling image mode is not enabled")
            return
        # 笔记 urls 列表，若为短视频类型则返回为空列表
        note_download_url: List[str] = douyin_store._extract_note_image_list(aweme_item)
        # 视频 url，永远存在，但为短视频类型时的文件其实是音频文件
        video_download_url: str = douyin_store._extract_video_download_url(aweme_item)
        if note_download_url:
            await self.get_aweme_images(aweme_item)
        else:
            await self.get_aweme_video(aweme_item)

    async def get_aweme_images(self, aweme_item: Dict):
        """
        get aweme images. please use get_aweme_media

        Args:
            aweme_item (Dict): 抖音作品详情
        """
        if not config.ENABLE_GET_MEIDAS:
            return
        aweme_id = aweme_item.get("aweme_id")
        # 笔记 urls 列表，若为短视频类型则返回为空列表
        note_download_url: List[str] = douyin_store._extract_note_image_list(aweme_item)

        if not note_download_url:
            return
        picNum = 0
        for url in note_download_url:
            if not url:
                continue
            content = await self.dy_client.get_aweme_media(url)
            await asyncio.sleep(random.random())
            if content is None:
                continue
            extension_file_name = f"{picNum:>03d}.jpeg"
            picNum += 1
            await douyin_store.update_dy_aweme_image(aweme_id, content, extension_file_name)

    async def get_aweme_video(self, aweme_item: Dict):
        """
        get aweme videos. please use get_aweme_media

        Args:
            aweme_item (Dict): 抖音作品详情
        """
        if not config.ENABLE_GET_MEIDAS:
            return
        aweme_id = aweme_item.get("aweme_id")

        # 视频 url，永远存在，但为短视频类型时的文件其实是音频文件
        video_download_url: str = douyin_store._extract_video_download_url(aweme_item)

        if not video_download_url:
            return
        content = await self.dy_client.get_aweme_media(video_download_url)
        await asyncio.sleep(random.random())
        if content is None:
            return
        extension_file_name = f"video.mp4"
        await douyin_store.update_dy_aweme_video(aweme_id, content, extension_file_name)
