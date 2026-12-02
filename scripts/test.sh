#!/usr/bin/env bash
# Run every test suite: backend (pytest) and frontend (typecheck + vitest).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/backend/.venv/bin/python"
[[ -x "$PY" ]] || PY="$ROOT/backend/.venv/Scripts/python.exe"

echo "== Backend tests"
(cd "$ROOT/backend" && "$PY" -m pytest -q)

echo "== Frontend typecheck + tests"
(cd "$ROOT/frontend" && npx tsc -b && npx vitest run)
