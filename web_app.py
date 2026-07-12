from __future__ import annotations

import json
import mimetypes
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse


PROJECT_ROOT = Path(__file__).resolve().parent
WEB_ROOT = PROJECT_ROOT / "web"
DATA_ROOT = PROJECT_ROOT / "data"
BROWSER_DATA_ROOT = PROJECT_ROOT / "browser_data"
ALLOWED_OUTPUT_SUFFIXES = {".csv", ".db", ".jsonl", ".png", ".sqlite"}
BROWSER_LOGIN_URL = os.getenv(
    "CRAWLER_UI_BROWSER_URL",
    "http://127.0.0.1:7900/vnc.html?autoconnect=1&resize=scale",
)
LOGIN_ARTIFACTS = (
    "douyin_login_qrcode.png",
    "douyin_verification.png",
    "douyin_login_unavailable.png",
)


class ApiError(ValueError):
    def __init__(self, message: str, status: HTTPStatus = HTTPStatus.BAD_REQUEST):
        super().__init__(message)
        self.status = status


def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "y"}:
            return True
        if normalized in {"0", "false", "no", "n"}:
            return False
    raise ApiError("布尔配置格式无效")


@dataclass(frozen=True)
class CrawlRequest:
    mode: str
    target: str
    login_type: str
    comments: bool
    sub_comments: bool
    headless: bool
    storage: str
    start_page: int
    cookie: str = field(repr=False)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "CrawlRequest":
        mode = str(payload.get("mode") or "search").strip().lower()
        if mode not in {"search", "detail", "creator"}:
            raise ApiError("不支持的采集模式")

        target = str(payload.get("target") or "").strip()
        if not target:
            raise ApiError("请填写关键词、视频链接或创作者链接")
        if len(target) > 10_000:
            raise ApiError("采集目标过长")

        login_type = str(payload.get("login_type") or "cookie").strip().lower()
        if login_type not in {"cookie", "qrcode"}:
            raise ApiError("不支持的登录方式")

        cookie = str(payload.get("cookie") or os.getenv("DOUYIN_COOKIE", "")).strip()
        if login_type == "qrcode":
            cookie = ""
        if login_type == "cookie" and not cookie:
            raise ApiError("Cookie 登录需要填写 Cookie")
        if len(cookie) > 100_000:
            raise ApiError("Cookie 长度异常")

        storage = str(payload.get("storage") or "json").strip().lower()
        if storage not in {"json", "csv"}:
            raise ApiError("前端当前支持 JSONL 或 CSV")

        try:
            start_page = int(payload.get("start_page") or 1)
        except (TypeError, ValueError) as exc:
            raise ApiError("起始页必须是整数") from exc
        if not 1 <= start_page <= 10_000:
            raise ApiError("起始页必须在 1 到 10000 之间")

        comments = _as_bool(payload.get("comments"), True)
        sub_comments = comments and _as_bool(payload.get("sub_comments"), False)
        headless = _as_bool(payload.get("headless"), True)
        if login_type == "qrcode":
            headless = False
        return cls(
            mode=mode,
            target=target,
            login_type=login_type,
            comments=comments,
            sub_comments=sub_comments,
            headless=headless,
            storage=storage,
            start_page=start_page,
            cookie=cookie,
        )

    def command(self) -> list[str]:
        command = [
            sys.executable,
            str(PROJECT_ROOT / "main.py"),
            "--type",
            self.mode,
            "--lt",
            self.login_type,
            "--save_data_option",
            self.storage,
            "--get_comment",
            str(self.comments).lower(),
            "--get_sub_comment",
            str(self.sub_comments).lower(),
            "--headless",
            str(self.headless).lower(),
        ]
        if self.mode == "search":
            command.extend(["--keywords", self.target, "--start", str(self.start_page)])
        elif self.mode == "detail":
            command.extend(["--specified_id", self.target])
        else:
            command.extend(["--creator_id", self.target])
        return command

    def environment(self) -> dict[str, str]:
        environment = os.environ.copy()
        environment["PYTHONUNBUFFERED"] = "1"
        if self.cookie:
            environment["DOUYIN_COOKIE"] = self.cookie
        else:
            environment.pop("DOUYIN_COOKIE", None)
        return environment

    def public_config(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "target": self.target,
            "login_type": self.login_type,
            "comments": self.comments,
            "sub_comments": self.sub_comments,
            "headless": self.headless,
            "storage": self.storage,
            "start_page": self.start_page,
        }


def _iso_timestamp(value: float | None) -> str | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()


def _format_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def list_output_files() -> list[dict[str, Any]]:
    if not DATA_ROOT.exists():
        return []
    files = []
    for path in DATA_ROOT.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in ALLOWED_OUTPUT_SUFFIXES:
            continue
        relative = path.relative_to(DATA_ROOT).as_posix()
        stat = path.stat()
        files.append(
            {
                "name": path.name,
                "path": relative,
                "size": stat.st_size,
                "size_label": _format_size(stat.st_size),
                "modified_at": _iso_timestamp(stat.st_mtime),
                "download_url": f"/api/files/{quote(relative, safe='/')}",
            }
        )
    files.sort(key=lambda item: item["modified_at"] or "", reverse=True)
    return files[:200]


def resolve_data_file(relative_path: str) -> Path:
    data_root = DATA_ROOT.resolve()
    candidate = (data_root / unquote(relative_path)).resolve()
    if candidate != data_root and data_root not in candidate.parents:
        raise ApiError("文件路径无效", HTTPStatus.FORBIDDEN)
    if not candidate.is_file():
        raise ApiError("文件不存在", HTTPStatus.NOT_FOUND)
    return candidate


class CrawlManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._process: subprocess.Popen[str] | None = None
        self._state = "idle"
        self._logs: deque[dict[str, Any]] = deque(maxlen=800)
        self._sequence = 0
        self._started_at: float | None = None
        self._ended_at: float | None = None
        self._exit_code: int | None = None
        self._pid: int | None = None
        self._config: dict[str, Any] | None = None

    def _append_log(self, text: str) -> None:
        clean_text = text.rstrip("\r\n")
        if not clean_text:
            return
        with self._lock:
            self._sequence += 1
            self._logs.append(
                {
                    "sequence": self._sequence,
                    "timestamp": _iso_timestamp(time.time()),
                    "text": clean_text,
                }
            )

    def start(self, request: CrawlRequest) -> dict[str, Any]:
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                raise ApiError("已有采集任务正在运行", HTTPStatus.CONFLICT)

            self._logs.clear()
            self._sequence = 0
            self._state = "starting"
            self._started_at = time.time()
            self._ended_at = None
            self._exit_code = None
            self._config = request.public_config()
            self._append_log(f"[控制台] 启动 {request.mode} 采集任务")

            if request.login_type == "qrcode":
                for filename in LOGIN_ARTIFACTS:
                    try:
                        (DATA_ROOT / filename).unlink(missing_ok=True)
                    except OSError as exc:
                        self._append_log(f"[控制台] 无法清理旧登录图片: {exc}")

            try:
                process = subprocess.Popen(
                    request.command(),
                    cwd=PROJECT_ROOT,
                    env=request.environment(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                )
            except OSError as exc:
                self._state = "failed"
                self._ended_at = time.time()
                self._append_log(f"[控制台] 启动失败: {exc}")
                raise ApiError("无法启动采集进程", HTTPStatus.INTERNAL_SERVER_ERROR) from exc

            self._process = process
            self._pid = process.pid
            self._state = "running"
            reader = threading.Thread(
                target=self._consume_output,
                args=(process, request.cookie),
                daemon=True,
                name=f"crawler-output-{process.pid}",
            )
            reader.start()
            return self.status()

    def _consume_output(self, process: subprocess.Popen[str], secret: str) -> None:
        if process.stdout is not None:
            for line in process.stdout:
                safe_line = line.replace(secret, "[已隐藏]") if secret else line
                self._append_log(safe_line)
        exit_code = process.wait()
        with self._lock:
            self._exit_code = exit_code
            self._ended_at = time.time()
            self._process = None
            if self._state == "stopping":
                self._state = "stopped"
            else:
                self._state = "succeeded" if exit_code == 0 else "failed"
            self._append_log(f"[控制台] 采集进程结束，退出码 {exit_code}")

    def stop(self) -> dict[str, Any]:
        with self._lock:
            process = self._process
            if process is None or process.poll() is not None:
                raise ApiError("当前没有运行中的任务", HTTPStatus.CONFLICT)
            self._state = "stopping"
            self._append_log("[控制台] 正在停止采集任务")
            process.terminate()
            threading.Thread(
                target=self._kill_if_needed,
                args=(process,),
                daemon=True,
                name=f"crawler-stop-{process.pid}",
            ).start()
            return self.status()

    def _kill_if_needed(self, process: subprocess.Popen[str]) -> None:
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self._append_log("[控制台] 清理超时，强制结束采集进程")
            process.kill()

    def status(self) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            end = self._ended_at or now
            elapsed = max(0, round(end - self._started_at)) if self._started_at else 0
            qr_path = DATA_ROOT / "douyin_login_qrcode.png"
            return {
                "state": self._state,
                "active": self._state in {"starting", "running", "stopping"},
                "pid": self._pid,
                "exit_code": self._exit_code,
                "started_at": _iso_timestamp(self._started_at),
                "ended_at": _iso_timestamp(self._ended_at),
                "elapsed_seconds": elapsed,
                "config": self._config,
                "logs": list(self._logs),
                "files": list_output_files(),
                "qr_ready": qr_path.is_file(),
                "qr_url": "/api/files/douyin_login_qrcode.png",
                "browser_login_url": BROWSER_LOGIN_URL,
            }

    def reset_login_state(self) -> dict[str, Any]:
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                raise ApiError("请先停止当前采集任务", HTTPStatus.CONFLICT)

            targets = (
                BROWSER_DATA_ROOT / "douyin_login_state.json",
                BROWSER_DATA_ROOT / "cdp_dy_user_data_dir",
                BROWSER_DATA_ROOT / "dy_user_data_dir",
            )
            for target in targets:
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink(missing_ok=True)

            self._append_log("[控制台] 登录状态已清除")
            return self.status()

    def shutdown(self) -> None:
        with self._lock:
            process = self._process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()


MANAGER = CrawlManager()


class CrawlerUiHandler(BaseHTTPRequestHandler):
    server_version = "DouyinCrawlerUI/1.0"

    def log_message(self, _format: str, *_args: Any) -> None:
        return

    def _send_common_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self'; "
            "script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
        )

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_common_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, path: Path, content_type: str) -> None:
        if not path.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "资源不存在"})
            return
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self._send_common_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_data_file(self, relative_path: str) -> None:
        path = resolve_data_file(relative_path)
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        disposition = "inline" if path.suffix.lower() == ".png" else "attachment"
        self.send_response(HTTPStatus.OK)
        self._send_common_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header(
            "Content-Disposition",
            f"{disposition}; filename*=UTF-8''{quote(path.name)}",
        )
        self.end_headers()
        with path.open("rb") as source:
            shutil.copyfileobj(source, self.wfile)

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ApiError("请求长度无效") from exc
        if length <= 0 or length > 200_000:
            raise ApiError("请求内容为空或过大")
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError("请求 JSON 无效") from exc
        if not isinstance(payload, dict):
            raise ApiError("请求 JSON 必须是对象")
        return payload

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/":
                self._serve_static(WEB_ROOT / "index.html", "text/html; charset=utf-8")
            elif parsed.path == "/static/styles.css":
                self._serve_static(WEB_ROOT / "styles.css", "text/css; charset=utf-8")
            elif parsed.path == "/static/app.js":
                self._serve_static(WEB_ROOT / "app.js", "text/javascript; charset=utf-8")
            elif parsed.path == "/api/status":
                self._send_json(HTTPStatus.OK, MANAGER.status())
            elif parsed.path.startswith("/api/files/"):
                self._serve_data_file(parsed.path.removeprefix("/api/files/"))
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "接口不存在"})
        except ApiError as exc:
            self._send_json(exc.status, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/crawls/start":
                request = CrawlRequest.from_payload(self._read_json())
                self._send_json(HTTPStatus.ACCEPTED, MANAGER.start(request))
            elif parsed.path == "/api/crawls/stop":
                self._send_json(HTTPStatus.ACCEPTED, MANAGER.stop())
            elif parsed.path == "/api/login/reset":
                self._read_json()
                self._send_json(HTTPStatus.OK, MANAGER.reset_login_state())
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "接口不存在"})
        except ApiError as exc:
            self._send_json(exc.status, {"error": str(exc)})
        except Exception as exc:
            MANAGER._append_log(f"[控制台] 服务错误: {exc}")
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "服务内部错误"})


class CrawlerUiServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    host = os.getenv("CRAWLER_UI_HOST", "0.0.0.0")
    port = int(os.getenv("CRAWLER_UI_PORT", "8000"))
    server = CrawlerUiServer((host, port), CrawlerUiHandler)

    def stop_server(_signum: int, _frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, stop_server)
    signal.signal(signal.SIGTERM, stop_server)
    print(f"Douyin crawler UI listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        MANAGER.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
