import unittest
from unittest.mock import AsyncMock, patch

import httpx

from media_platform.douyin.exception import DataFetchError
from media_platform.douyin.client import DouYinClient


class DouyinCommentPaginationTests(unittest.IsolatedAsyncioTestCase):
    def make_client(self) -> DouYinClient:
        return DouYinClient(
            headers={"User-Agent": "test"},
            playwright_page=None,
            cookie_dict={},
        )

    async def test_empty_page_stops_without_looping(self):
        client = self.make_client()
        client.get_aweme_comments = AsyncMock(
            return_value={"has_more": 1, "cursor": 0, "comments": []}
        )

        result = await client.get_aweme_all_comments("1", crawl_interval=0)

        self.assertEqual(result, [])
        client.get_aweme_comments.assert_awaited_once()

    async def test_sub_comments_do_not_reduce_top_level_limit(self):
        client = self.make_client()
        client.get_aweme_comments = AsyncMock(
            side_effect=[
                {
                    "has_more": 1,
                    "cursor": 1,
                    "comments": [
                        {"cid": "c1", "reply_comment_total": 1},
                        {"cid": "c2", "reply_comment_total": 1},
                    ],
                },
                {
                    "has_more": 0,
                    "cursor": 2,
                    "comments": [{"cid": "c3", "reply_comment_total": 0}],
                },
            ]
        )
        client.get_sub_comments = AsyncMock(
            side_effect=[
                {"has_more": 0, "cursor": 1, "comments": [{"cid": "r1"}]},
                {"has_more": 0, "cursor": 1, "comments": [{"cid": "r2"}]},
            ]
        )

        result = await client.get_aweme_all_comments(
            "1",
            crawl_interval=0,
            is_fetch_sub_comments=True,
            max_count=3,
        )

        self.assertEqual([item["cid"] for item in result], ["c1", "c2", "r1", "r2", "c3"])
        self.assertEqual(client.get_aweme_comments.await_count, 2)

    async def test_pong_accepts_current_douyin_session_cookie(self):
        client = self.make_client()
        client.playwright_page = AsyncMock()
        client.playwright_page.evaluate = AsyncMock(return_value={})
        browser_context = AsyncMock()
        browser_context.cookies = AsyncMock(
            return_value=[{"name": "sessionid", "value": "active-session"}]
        )

        self.assertTrue(await client.pong(browser_context))


class _FakeHttpClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.call_count = 0

    async def request(self, *_args, **_kwargs):
        self.call_count += 1
        return next(self.responses)


class DouyinRequestRetryTests(unittest.IsolatedAsyncioTestCase):
    def make_response(self, status_code: int, json_data=None):
        request = httpx.Request("GET", "https://www.douyin.com/test")
        return httpx.Response(status_code, json=json_data, request=request)

    async def test_retryable_status_is_retried(self):
        client = DouYinClient(
            headers={"User-Agent": "test"},
            playwright_page=None,
            cookie_dict={},
            max_retries=3,
            min_interval=0,
            backoff_base=0,
            backoff_max=0,
        )
        fake_http_client = _FakeHttpClient(
            [self.make_response(503), self.make_response(200, {"ok": True})]
        )
        client._get_http_client = AsyncMock(return_value=fake_http_client)
        client._wait_for_request_slot = AsyncMock()

        with patch("media_platform.douyin.client.asyncio.sleep", new=AsyncMock()):
            result = await client.request("GET", "https://www.douyin.com/test")

        self.assertEqual(result, {"ok": True})
        self.assertEqual(fake_http_client.call_count, 2)

    async def test_non_retryable_status_fails_once(self):
        client = DouYinClient(
            headers={"User-Agent": "test"},
            playwright_page=None,
            cookie_dict={},
            max_retries=3,
            min_interval=0,
        )
        fake_http_client = _FakeHttpClient([self.make_response(403)])
        client._get_http_client = AsyncMock(return_value=fake_http_client)
        client._wait_for_request_slot = AsyncMock()

        with self.assertRaises(DataFetchError):
            await client.request("GET", "https://www.douyin.com/test")

        self.assertEqual(fake_http_client.call_count, 1)


if __name__ == "__main__":
    unittest.main()
