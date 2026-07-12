import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

from store import douyin as douyin_store
from store.douyin._store_impl import DouyinDbStoreImplement


class _Result:
    def scalar_one_or_none(self):
        return None


class _Session:
    def __init__(self):
        self.added = []

    async def execute(self, _statement):
        return _Result()

    def add(self, item):
        self.added.append(item)


class DouyinDatabaseStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_video_without_title_is_still_inserted(self):
        session = _Session()

        @asynccontextmanager
        async def fake_get_session():
            yield session

        with patch("store.douyin._store_impl.get_session", fake_get_session):
            await DouyinDbStoreImplement().store_content(
                {"aweme_id": "7525082444551310602", "title": ""}
            )

        self.assertEqual(len(session.added), 1)
        self.assertEqual(session.added[0].title, "")

    async def test_aweme_response_is_transformed_and_stored(self):
        store = AsyncMock()
        aweme = {
            "aweme_id": "1",
            "desc": "人工智能视频",
            "author": {"uid": "u1", "nickname": "作者"},
            "statistics": {"digg_count": 3, "comment_count": 2},
        }

        with patch.object(
            douyin_store.DouyinStoreFactory, "create_store", return_value=store
        ):
            await douyin_store.update_douyin_aweme(aweme)

        stored = store.store_content.await_args.kwargs["content_item"]
        self.assertEqual(stored["aweme_id"], "1")
        self.assertEqual(stored["title"], "人工智能视频")
        self.assertGreater(stored["last_modify_ts"], 0)


if __name__ == "__main__":
    unittest.main()
