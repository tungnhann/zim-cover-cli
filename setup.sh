#!/usr/bin/env bash
# Cài đặt một lần trên máy người dùng (Linux, macOS). Cần Node.js và uv.
set -e; cd "$(dirname "$0")"
command -v npm >/dev/null || { echo "Cần cài Node.js trước: https://nodejs.org"; exit 1; }
command -v uv >/dev/null || { echo "Cần cài uv trước: https://docs.astral.sh/uv"; exit 1; }
command -v claude >/dev/null || npm install -g @anthropic-ai/claude-code
command -v codex >/dev/null || npm install -g @openai/codex
[ -e .venv ] || uv venv -p 3.12 .venv
uv pip install -q -p .venv -r requirements.txt
[ -f .env ] || cp .env.example .env
grep -q '^TEXT_ENGINE=codex' .env || claude auth status 2>/dev/null | grep -q '"loggedIn": true' || claude auth login
codex login status 2>&1 | grep -qi 'logged in' || codex login
echo "Xong. Chạy ./run.sh để mở ứng dụng."
