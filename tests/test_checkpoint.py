import tempfile
import unittest
from pathlib import Path

from tools.checkpoint import CrawlCheckpoint


class CrawlCheckpointTests(unittest.TestCase):
    def test_checkpoint_can_be_restored_and_cleared(self):
        with tempfile.TemporaryDirectory() as directory:
            signature = {"mode": "search", "keywords": "人工智能"}
            checkpoint = CrawlCheckpoint("search", signature, directory)
            checkpoint.update({"next_page": 3, "seen_ids": ["1", "2"]})

            restored = CrawlCheckpoint("search", signature, directory)
            self.assertEqual(restored.get("next_page"), 3)
            self.assertEqual(restored.get("seen_ids"), ["1", "2"])
            self.assertTrue(restored.path.exists())

            restored.clear()
            self.assertFalse(Path(restored.path).exists())

    def test_non_object_checkpoint_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = CrawlCheckpoint("search", {}, directory)
            checkpoint.path.parent.mkdir(parents=True, exist_ok=True)
            checkpoint.path.write_text("[]", encoding="utf-8")

            restored = CrawlCheckpoint("search", {}, directory)

            self.assertEqual(restored.data, {})
