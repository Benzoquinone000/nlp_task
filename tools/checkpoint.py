import hashlib
import json
from pathlib import Path
from typing import Any

from .logging_config import logger


class CrawlCheckpoint:
    def __init__(
        self,
        mode: str,
        signature: dict[str, Any],
        directory: str,
        enabled: bool = True,
    ) -> None:
        self.enabled = enabled
        digest = hashlib.sha256(
            json.dumps(signature, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]
        self.path = Path(directory) / f"{mode}_{digest}.json"
        self.data = self._load()

    def _load(self) -> dict[str, Any]:
        if not self.enabled or not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("checkpoint root must be a JSON object")
            return data
        except (OSError, ValueError) as exc:
            logger.warning(f"[CrawlCheckpoint] ignoring invalid checkpoint: {exc}")
            return {}

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.update({key: value})

    def update(self, values: dict[str, Any]) -> None:
        if not self.enabled:
            return
        next_data = {**self.data, **values}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.path.with_suffix(".tmp")
        temporary_path.write_text(
            json.dumps(next_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary_path.replace(self.path)
        self.data = next_data

    def clear(self) -> None:
        self.data.clear()
        if self.enabled:
            self.path.unlink(missing_ok=True)
