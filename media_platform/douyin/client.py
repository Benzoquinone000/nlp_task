# -*- coding: utf-8 -*-
# Copyright (c) 2025 relakkes@gmail.com
#
# This file is part of MediaCrawler project.
# Repository: https://github.com/NanmiCoder/MediaCrawler/blob/main/media_platform/douyin/client.py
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
import copy
import json
import random
import urllib.parse
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Union

import httpx
from playwright.async_api import BrowserContext, Page

from base.base_crawler import AbstractApiClient
from proxy.proxy_mixin import ProxyRefreshMixin
from tools import utils
from var import source_keyword_var

if TYPE_CHECKING:
    from proxy.proxy_ip_pool import ProxyIpPool

from .exception import DataFetchError
from .field import PublishTimeType, SearchChannelType, SearchSortType
from .help import get_a_bogus, get_web_id, has_douyin_auth_cookie


class DouYinClient(AbstractApiClient, ProxyRefreshMixin):
    SEARCH_PAGE_SIZE = 15

    def __init__(
        self,
        timeout=60,  # 若开启爬取媒体选项，抖音的短视频需要更久的超时时间
        proxy=None,
        *,
        headers: Dict,
        playwright_page: Optional[Page],
        cookie_dict: Dict,
        proxy_ip_pool: Optional["ProxyIpPool"] = None,
        max_retries: int = 3,
        min_interval: float = 1.0,
        backoff_base: float = 1.0,
        backoff_max: float = 10.0,
    ):
        self.proxy = proxy
        self.timeout = timeout
        self.headers = headers
        self._host = "https://www.douyin.com"
        self.playwright_page = playwright_page
        self.cookie_dict = cookie_dict
        self.web_id = get_web_id()
        self.max_retries = max(1, max_retries)
        self.min_interval = max(0.0, min_interval)
        self.backoff_base = max(0.0, backoff_base)
        self.backoff_max = max(self.backoff_base, backoff_max)
        self._http_client: Optional[httpx.AsyncClient] = None
        self._http_client_proxy: Optional[str] = None
        self._network_lock = asyncio.Lock()
        self._last_request_at = 0.0
        # 初始化代理池（来自 ProxyRefreshMixin）
        self.init_proxy_pool(proxy_ip_pool)

    async def _get_http_client(self) -> httpx.AsyncClient:
        if (
            self._http_client is not None
            and not self._http_client.is_closed
            and self._http_client_proxy == self.proxy
        ):
            return self._http_client

        if self._http_client is not None and not self._http_client.is_closed:
            await self._http_client.aclose()

        self._http_client = httpx.AsyncClient(
            proxy=self.proxy,
            timeout=self.timeout,
            follow_redirects=True,
        )
        self._http_client_proxy = self.proxy
        return self._http_client

    async def _wait_for_request_slot(self) -> None:
        loop = asyncio.get_running_loop()
        wait_seconds = self.min_interval - (loop.time() - self._last_request_at)
        if wait_seconds > 0:
            await asyncio.sleep(wait_seconds)
        self._last_request_at = loop.time()

    def _get_retry_delay(
        self, attempt: int, response: Optional[httpx.Response] = None
    ) -> float:
        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(float(retry_after), self.backoff_max)
                except ValueError:
                    pass

        delay = min(self.backoff_base * (2 ** attempt), self.backoff_max)
        return delay + random.uniform(0, min(delay * 0.2, 1.0))

    async def aclose(self) -> None:
        if self._http_client is not None and not self._http_client.is_closed:
            await self._http_client.aclose()
        self._http_client = None
        self._http_client_proxy = None

    async def __process_req_params(
        self,
        uri: str,
        params: Optional[Dict] = None,
        headers: Optional[Dict] = None,
        request_method="GET",
    ):

        if not params:
            return
        headers = headers or self.headers
        local_storage: Dict = await self.playwright_page.evaluate("() => window.localStorage")  # type: ignore
        common_params = {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "version_code": "190600",
            "version_name": "19.6.0",
            "update_version_code": "170400",
            "pc_client_type": "1",
            "cookie_enabled": "true",
            "browser_language": "zh-CN",
            "browser_platform": "MacIntel",
            "browser_name": "Chrome",
            "browser_version": "125.0.0.0",
            "browser_online": "true",
            "engine_name": "Blink",
            "os_name": "Mac OS",
            "os_version": "10.15.7",
            "cpu_core_num": "8",
            "device_memory": "8",
            "engine_version": "109.0",
            "platform": "PC",
            "screen_width": "2560",
            "screen_height": "1440",
            'effective_type': '4g',
            "round_trip_time": "50",
            "webid": self.web_id,
            "msToken": local_storage.get("xmst"),
        }
        params.update(common_params)
        query_string = urllib.parse.urlencode(params)

        # 20240927 a-bogus更新（JS版本）
        post_data = {}
        if request_method == "POST":
            post_data = params

        if "/v1/web/general/search" not in uri:
            a_bogus = await get_a_bogus(uri, query_string, post_data, headers["User-Agent"], self.playwright_page)
            params["a_bogus"] = a_bogus

    async def _request_response(self, method: str, url: str, **kwargs) -> httpx.Response:
        retryable_status_codes = {408, 425, 429, 500, 502, 503, 504}
        last_error: Optional[Exception] = None
        attempts_made = 0

        for attempt in range(self.max_retries):
            attempts_made = attempt + 1
            response: Optional[httpx.Response] = None
            try:
                async with self._network_lock:
                    await self._refresh_proxy_if_expired()
                    await self._wait_for_request_slot()
                    client = await self._get_http_client()
                    response = await client.request(method, url, **kwargs)

                if response.status_code in retryable_status_codes:
                    raise httpx.HTTPStatusError(
                        f"Retryable status {response.status_code}",
                        request=response.request,
                        response=response,
                    )

                response.raise_for_status()
                return response
            except httpx.HTTPStatusError as exc:
                last_error = exc
                if (
                    exc.response.status_code not in retryable_status_codes
                    or attempt == self.max_retries - 1
                ):
                    break
            except httpx.TransportError as exc:
                last_error = exc
                if attempt == self.max_retries - 1:
                    break
            delay = self._get_retry_delay(attempt, response)
            utils.logger.warning(
                f"[DouYinClient] attempt {attempt + 1}/{self.max_retries} "
                f"failed for {url}; retry in {delay:.2f}s: {last_error}"
            )
            await asyncio.sleep(delay)

        response_text = response.text[:500] if response is not None else ""
        raise DataFetchError(
            f"Request failed after {attempts_made} attempts: {last_error}; "
            f"response={response_text}"
        ) from last_error

    async def request(self, method, url, **kwargs):
        response = await self._request_response(method, url, **kwargs)
        if not response.content or response.text == "blocked":
            raise DataFetchError("Douyin returned an empty or blocked response")
        try:
            return response.json()
        except (ValueError, TypeError) as exc:
            raise DataFetchError(
                f"Invalid Douyin response: {exc}; response={response.text[:500]}"
            ) from exc

    async def get(self, uri: str, params: Optional[Dict] = None, headers: Optional[Dict] = None):
        """
        GET请求
        """
        await self.__process_req_params(uri, params, headers)
        headers = headers or self.headers
        return await self.request(method="GET", url=f"{self._host}{uri}", params=params, headers=headers)

    async def post(self, uri: str, data: dict, headers: Optional[Dict] = None):
        await self.__process_req_params(uri, data, headers)
        headers = headers or self.headers
        return await self.request(method="POST", url=f"{self._host}{uri}", data=data, headers=headers)

    async def pong(self, browser_context: BrowserContext) -> bool:
        local_storage = await self.playwright_page.evaluate("() => window.localStorage")
        if local_storage.get("HasUserLogin", "") == "1":
            return True

        _, cookie_dict = utils.convert_cookies(await browser_context.cookies())
        return has_douyin_auth_cookie(cookie_dict)

    async def update_cookies(self, browser_context: BrowserContext):
        cookie_str, cookie_dict = utils.convert_cookies(await browser_context.cookies())
        self.headers["Cookie"] = cookie_str
        self.cookie_dict = cookie_dict

    async def search_info_by_keyword(
        self,
        keyword: str,
        offset: int = 0,
        search_channel: SearchChannelType = SearchChannelType.GENERAL,
        sort_type: SearchSortType = SearchSortType.GENERAL,
        publish_time: PublishTimeType = PublishTimeType.UNLIMITED,
        search_id: str = "",
    ):
        """
        DouYin Web Search API
        :param keyword:
        :param offset:
        :param search_channel:
        :param sort_type:
        :param publish_time: ·
        :param search_id: ·
        :return:
        """
        query_params = {
            'search_channel': search_channel.value,
            'enable_history': '1',
            'keyword': keyword,
            'search_source': 'tab_search',
            'query_correct_type': '1',
            'is_filter_search': '0',
            'from_group_id': '7378810571505847586',
            'offset': offset,
            'count': str(self.SEARCH_PAGE_SIZE),
            'need_filter_settings': '1',
            'list_type': 'multi',
            'search_id': search_id,
        }
        if sort_type.value != SearchSortType.GENERAL.value or publish_time.value != PublishTimeType.UNLIMITED.value:
            query_params["filter_selected"] = json.dumps({"sort_type": str(sort_type.value), "publish_time": str(publish_time.value)})
            query_params["is_filter_search"] = 1
            query_params["search_source"] = "tab_search"
        referer_url = f"https://www.douyin.com/search/{keyword}?aid=f594bbd9-a0e2-4651-9319-ebe3cb6298c1&type=general"
        headers = copy.copy(self.headers)
        headers["Referer"] = urllib.parse.quote(referer_url, safe=':/')
        return await self.get("/aweme/v1/web/general/search/single/", query_params, headers=headers)

    async def get_video_by_id(self, aweme_id: str) -> Any:
        """
        DouYin Video Detail API
        :param aweme_id:
        :return:
        """
        params = {"aweme_id": aweme_id}
        headers = copy.copy(self.headers)
        headers.pop("Origin", None)
        res = await self.get("/aweme/v1/web/aweme/detail/", params, headers)
        return res.get("aweme_detail", {})

    async def get_aweme_comments(self, aweme_id: str, cursor: int = 0):
        """get note comments

        """
        uri = "/aweme/v1/web/comment/list/"
        params = {"aweme_id": aweme_id, "cursor": cursor, "count": 20, "item_type": 0}
        keywords = source_keyword_var.get()
        referer_url = "https://www.douyin.com/search/" + keywords + '?aid=3a3cec5a-9e27-4040-b6aa-ef548c2c1138&publish_time=0&sort_type=0&source=search_history&type=general'
        headers = copy.copy(self.headers)
        headers["Referer"] = urllib.parse.quote(referer_url, safe=':/')
        return await self.get(uri, params, headers=headers)

    async def get_sub_comments(self, aweme_id: str, comment_id: str, cursor: int = 0):
        """
            获取子评论
        """
        uri = "/aweme/v1/web/comment/list/reply/"
        params = {
            'comment_id': comment_id,
            "cursor": cursor,
            "count": 20,
            "item_type": 0,
            "item_id": aweme_id,
        }
        keywords = source_keyword_var.get()
        referer_url = "https://www.douyin.com/search/" + keywords + '?aid=3a3cec5a-9e27-4040-b6aa-ef548c2c1138&publish_time=0&sort_type=0&source=search_history&type=general'
        headers = copy.copy(self.headers)
        headers["Referer"] = urllib.parse.quote(referer_url, safe=':/')
        return await self.get(uri, params, headers=headers)

    async def get_aweme_all_comments(
        self,
        aweme_id: str,
        crawl_interval: float = 1.0,
        is_fetch_sub_comments=False,
        callback: Optional[Callable] = None,
        max_count: int = 10,
    ):
        """
        获取帖子的所有评论，包括子评论
        :param aweme_id: 帖子ID
        :param crawl_interval: 抓取间隔
        :param is_fetch_sub_comments: 是否抓取子评论
        :param callback: 回调函数，用于处理抓取到的评论
        :param max_count: 一次帖子爬取的最大评论数量
        :return: 评论列表
        """
        result: List[Dict] = []
        comments_cursor = 0
        comments_has_more = True
        seen_cursors = set()
        top_level_count = 0

        while comments_has_more and top_level_count < max_count:
            if comments_cursor in seen_cursors:
                utils.logger.warning(
                    f"[DouYinClient.get_aweme_all_comments] repeated cursor {comments_cursor} for {aweme_id}"
                )
                break
            seen_cursors.add(comments_cursor)

            comments_res = await self.get_aweme_comments(aweme_id, comments_cursor)
            next_cursor = comments_res.get("cursor", comments_cursor)
            comments_has_more = bool(comments_res.get("has_more", 0))
            comments = comments_res.get("comments") or []
            if not comments:
                break

            remaining = max_count - top_level_count
            comments = comments[:remaining]
            top_level_count += len(comments)
            result.extend(comments)

            if callback:
                await callback(aweme_id, comments)

            if is_fetch_sub_comments:
                for comment in comments:
                    if int(comment.get("reply_comment_total") or 0) <= 0:
                        continue
                    comment_id = comment.get("cid")
                    if not comment_id:
                        continue
                    sub_comments = await self._get_all_sub_comments(
                        aweme_id=aweme_id,
                        comment_id=comment_id,
                        crawl_interval=crawl_interval,
                        callback=callback,
                    )
                    result.extend(sub_comments)

            if comments_has_more and next_cursor == comments_cursor:
                utils.logger.warning(
                    f"[DouYinClient.get_aweme_all_comments] cursor did not advance for {aweme_id}"
                )
                break
            comments_cursor = next_cursor
            if comments_has_more and top_level_count < max_count:
                await asyncio.sleep(crawl_interval)

        return result

    async def _get_all_sub_comments(
        self,
        aweme_id: str,
        comment_id: str,
        crawl_interval: float,
        callback: Optional[Callable] = None,
    ) -> List[Dict]:
        result: List[Dict] = []
        cursor = 0
        has_more = True
        seen_cursors = set()
        seen_comment_ids = set()

        while has_more:
            if cursor in seen_cursors:
                utils.logger.warning(
                    f"[DouYinClient._get_all_sub_comments] repeated cursor {cursor} for comment {comment_id}"
                )
                break
            seen_cursors.add(cursor)

            response = await self.get_sub_comments(aweme_id, comment_id, cursor)
            next_cursor = response.get("cursor", cursor)
            has_more = bool(response.get("has_more", 0))
            comments = response.get("comments") or []
            if not comments:
                break

            new_comments = []
            for comment in comments:
                sub_comment_id = comment.get("cid")
                if sub_comment_id and sub_comment_id in seen_comment_ids:
                    continue
                if sub_comment_id:
                    seen_comment_ids.add(sub_comment_id)
                new_comments.append(comment)

            if not new_comments:
                break
            result.extend(new_comments)
            if callback:
                await callback(aweme_id, new_comments)

            if has_more and next_cursor == cursor:
                utils.logger.warning(
                    f"[DouYinClient._get_all_sub_comments] cursor did not advance for comment {comment_id}"
                )
                break
            cursor = next_cursor
            if has_more:
                await asyncio.sleep(crawl_interval)

        return result

    async def get_user_info(self, sec_user_id: str):
        uri = "/aweme/v1/web/user/profile/other/"
        params = {
            "sec_user_id": sec_user_id,
            "publish_video_strategy_type": 2,
            "personal_center_strategy": 1,
        }
        return await self.get(uri, params)

    async def get_user_aweme_posts(self, sec_user_id: str, max_cursor: str = "") -> Dict:
        uri = "/aweme/v1/web/aweme/post/"
        params = {
            "sec_user_id": sec_user_id,
            "count": 18,
            "max_cursor": max_cursor,
            "locate_query": "false",
            "publish_video_strategy_type": 2,
            'verifyFp': 'verify_ma3hrt8n_q2q2HyYA_uLyO_4N6D_BLvX_E2LgoGmkA1BU',
            'fp': 'verify_ma3hrt8n_q2q2HyYA_uLyO_4N6D_BLvX_E2LgoGmkA1BU'
        }
        return await self.get(uri, params)

    async def get_all_user_aweme_posts(
        self,
        sec_user_id: str,
        callback: Optional[Callable] = None,
        crawl_interval: float = 1.0,
    ):
        posts_has_more = True
        max_cursor = ""
        result = []
        seen_cursors = set()
        seen_aweme_ids = set()

        while posts_has_more:
            if max_cursor in seen_cursors:
                utils.logger.warning(
                    f"[DouYinClient.get_all_user_aweme_posts] repeated cursor for {sec_user_id}"
                )
                break
            seen_cursors.add(max_cursor)

            aweme_post_res = await self.get_user_aweme_posts(sec_user_id, max_cursor)
            posts_has_more = bool(aweme_post_res.get("has_more", 0))
            next_cursor = aweme_post_res.get("max_cursor", max_cursor)
            aweme_list = aweme_post_res.get("aweme_list") or []
            aweme_list = [
                aweme
                for aweme in aweme_list
                if aweme.get("aweme_id") not in seen_aweme_ids
            ]
            for aweme in aweme_list:
                seen_aweme_ids.add(aweme.get("aweme_id"))
            utils.logger.info(f"[DouYinClient.get_all_user_aweme_posts] get sec_user_id:{sec_user_id} video len : {len(aweme_list)}")
            if not aweme_list and posts_has_more:
                break
            if callback:
                await callback(aweme_list)
            result.extend(aweme_list)
            if posts_has_more and next_cursor == max_cursor:
                break
            max_cursor = next_cursor
            if posts_has_more:
                await asyncio.sleep(crawl_interval)
        return result

    async def get_aweme_media(self, url: str) -> Union[bytes, None]:
        try:
            response = await self._request_response("GET", url)
            return response.content or None
        except DataFetchError as exc:
            utils.logger.error(f"[DouYinClient.get_aweme_media] {url}: {exc}")
            return None

    async def resolve_short_url(self, short_url: str) -> str:
        """
        解析抖音短链接,获取重定向后的真实URL
        Args:
            short_url: 短链接,如 https://v.douyin.com/iF12345ABC/
        Returns:
            重定向后的完整URL
        """
        try:
            utils.logger.info(f"[DouYinClient.resolve_short_url] Resolving short URL: {short_url}")
            response = await self._request_response("GET", short_url, timeout=10)
            resolved_url = str(response.url)
            if resolved_url.rstrip("/") == short_url.rstrip("/"):
                utils.logger.warning(
                    f"[DouYinClient.resolve_short_url] URL did not redirect: {short_url}"
                )
                return ""
            utils.logger.info(f"[DouYinClient.resolve_short_url] Resolved to: {resolved_url}")
            return resolved_url
        except DataFetchError as exc:
            utils.logger.error(f"[DouYinClient.resolve_short_url] {short_url}: {exc}")
            return ""
