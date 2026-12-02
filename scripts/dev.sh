#!/usr/bin/env bash
# PIXELFRAME development launcher (Linux / macOS).
# Starts the FastAPI backend (simulator mode) and the Vite dev server.
#   ./scripts/dev.sh             # backend :8000 + frontend :5173
#   ./scripts/dev.sh --window    # also open the Tk simulator window
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/backend/.venv"

if [[ ! -x "$VENV/bin/python" ]]; then
  echo "Creating Python virtual environment..."
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --upgrade pip
  "$VENV/bin/pip" install -r "$ROOT/backend/requirements-dev.txt"
fi
if [[ ! -d "$ROOT/frontend/node_modules" ]]; then
  (cd "$ROOT/frontend" && npm install)
fi

export PIXELFRAME_DISPLAY_DRIVER=simulator
[[ "${1:-}" == "--window" ]] && export PIXELFRAME_SIMULATOR_WINDOW=true

(cd "$ROOT/backend" && exec "$VENV/bin/python" -m pixelframe) &
BACKEND=$!
trap 'kill $BACKEND 2>/dev/null || true' EXIT INT TERM

echo
echo "Dashboard: http://localhost:5173   API docs: http://localhost:8000/docs"
echo
cd "$ROOT/frontend" && npm run dev
