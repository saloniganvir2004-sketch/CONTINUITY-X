#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${ROOT_DIR}/.venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
  echo "Virtualenv not found at .venv/bin/python" >&2
  exit 1
fi

echo "Starting CONTINUITY-X FastAPI backend on http://127.0.0.1:8001 ..."
"$PYTHON_BIN" -m uvicorn backend.main:app --host 127.0.0.1 --port 8001 &
API_PID=$!

cleanup() {
  echo "Stopping backend (PID $API_PID)..."
  kill "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT

sleep 2
echo "Starting CONTINUITY-X Streamlit dashboard on http://127.0.0.1:8502 ..."
"$PYTHON_BIN" -m streamlit run dashboard/app.py --server.port 8502 --server.headless true
