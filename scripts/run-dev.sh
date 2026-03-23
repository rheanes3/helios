#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -d .venv ]]; then
    python3 -m venv .venv
fi

source .venv/bin/activate
python -m pip install --upgrade pip wheel
pip install -r requirements.txt -r requirements-dev.txt

echo "Starting Aster Agent..."
exec uvicorn app:app --host 127.0.0.1 --port 8712 --reload
