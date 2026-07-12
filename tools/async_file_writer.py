# -*- coding: utf-8 -*-

import asyncio
import csv
import io
import json
import os
import pathlib
from datetime import datetime
from typing import Dict

import aiofiles


class AsyncFileWriter:
    def __init__(self, platform: str, crawler_type: str):
        self.lock = asyncio.Lock()
        self.platform = platform
        self.crawler_type = crawler_type
        self.run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self._csv_headers: dict[str, list[str]] = {}

    def _get_file_path(self, file_type: str, item_type: str) -> str:
        base_path = f"data/{self.platform}/{file_type}"
        pathlib.Path(base_path).mkdir(parents=True, exist_ok=True)
        file_name = f"{self.crawler_type}_{item_type}_{self.run_id}.{file_type}"
        return f"{base_path}/{file_name}"

    async def write_to_csv(self, item: Dict, item_type: str):
        file_path = self._get_file_path("csv", item_type)
        async with self.lock:
            file_exists = os.path.exists(file_path)
            headers = self._csv_headers.setdefault(item_type, list(item.keys()))

            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=headers, extrasaction="ignore")
            if not file_exists or os.path.getsize(file_path) == 0:
                writer.writeheader()
            writer.writerow(item)

            async with aiofiles.open(file_path, "a", encoding="utf-8-sig", newline="") as f:
                await f.write(buffer.getvalue())

    async def write_single_item_to_json(self, item: Dict, item_type: str):
        file_path = self._get_file_path("jsonl", item_type)
        line = json.dumps(item, ensure_ascii=False, default=str)
        async with self.lock:
            async with aiofiles.open(file_path, "a", encoding="utf-8") as f:
                await f.write(line + "\n")
