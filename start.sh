#!/usr/bin/env bash
# NBAbets launcher for macOS/Linux:  ./start.sh
set -e
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "[NBAbets] Creating virtual environment..."
  python3 -m venv .venv
fi
source .venv/bin/activate

echo "[NBAbets] Installing/updating packages..."
python -m pip install -q --disable-pip-version-check -r requirements.txt

[ -f .env ] || cp .env.example .env

echo "[NBAbets] Starting at http://localhost:8000  (Ctrl+C to stop)"
( sleep 3; (command -v open >/dev/null && open http://localhost:8000) || (command -v xdg-open >/dev/null && xdg-open http://localhost:8000) || true ) &
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
