#!/usr/bin/env bash
set -euo pipefail

export DISPLAY="${DISPLAY:-:99}"

Xvfb "$DISPLAY" -screen 0 1440x900x24 -ac -noreset >/tmp/xvfb.log 2>&1 &
sleep 0.5
x11vnc \
  -display "$DISPLAY" \
  -forever \
  -shared \
  -nopw \
  -noxdamage \
  -rfbport 5900 \
  >/tmp/x11vnc.log 2>&1 &
uv run python /app/tools/vnc_gateway.py >/tmp/vnc_gateway.log 2>&1 &

exec "$@"
