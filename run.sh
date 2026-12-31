#!/usr/bin/env bash
# Chỉ mở trên máy này (127.0.0.1): gói tháng là của cá nhân, không phục vụ người khác qua mạng.
cd "$(dirname "$0")"; P="${PORT:-8001}"
(sleep 3; xdg-open "http://localhost:$P" 2>/dev/null || open "http://localhost:$P" 2>/dev/null) &
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$P"
