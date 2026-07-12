from __future__ import annotations

import asyncio
import mimetypes
import os
from http import HTTPStatus
from pathlib import Path
from urllib.parse import unquote, urlsplit

from websockets.server import WebSocketServerProtocol, serve


WEB_ROOT = Path(os.getenv("NOVNC_WEB_ROOT", "/opt/novnc")).resolve()
VNC_HOST = os.getenv("VNC_HOST", "127.0.0.1")
VNC_PORT = int(os.getenv("VNC_PORT", "5900"))
GATEWAY_HOST = os.getenv("VNC_GATEWAY_HOST", "0.0.0.0")
GATEWAY_PORT = int(os.getenv("VNC_GATEWAY_PORT", "7900"))


def _static_response(path: str):
    request_path = unquote(urlsplit(path).path)
    relative = request_path.lstrip("/") or "vnc.html"
    candidate = (WEB_ROOT / relative).resolve()
    if WEB_ROOT not in candidate.parents or not candidate.is_file():
        return HTTPStatus.NOT_FOUND, [], b"Not found"

    body = candidate.read_bytes()
    content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
    return HTTPStatus.OK, [
        ("Content-Type", content_type),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
    ], body


async def _process_request(path: str, _headers):
    if urlsplit(path).path == "/websockify":
        return None
    return _static_response(path)


async def _proxy(websocket: WebSocketServerProtocol) -> None:
    try:
        reader, writer = await asyncio.open_connection(VNC_HOST, VNC_PORT)
    except OSError:
        await websocket.close(code=1011, reason="VNC server is unavailable")
        return

    async def websocket_to_vnc() -> None:
        async for message in websocket:
            if isinstance(message, str):
                message = message.encode()
            writer.write(message)
            await writer.drain()

    async def vnc_to_websocket() -> None:
        while data := await reader.read(64 * 1024):
            await websocket.send(data)

    tasks = {
        asyncio.create_task(websocket_to_vnc()),
        asyncio.create_task(vnc_to_websocket()),
    }
    try:
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    finally:
        writer.close()
        await writer.wait_closed()


async def main() -> None:
    async with serve(
        _proxy,
        GATEWAY_HOST,
        GATEWAY_PORT,
        process_request=_process_request,
        max_size=None,
    ):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
