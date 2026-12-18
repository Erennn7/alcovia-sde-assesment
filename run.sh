#!/usr/bin/env bash
# Start the tool service: ./run.sh   Needs Python 3.11+. Env: PORT (default 8000), HOST (default 127.0.0.1).
set -euo pipefail
cd "$(dirname "$0")"
supported() { "$1" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; }
if [ ! -x .venv/bin/python ]; then
  PYTHON=$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3 || true)
  if [ -z "$PYTHON" ] || ! supported "$PYTHON"; then
    echo "run.sh: Python 3.11+ is required; install python3.13, 3.12 or 3.11 and retry." >&2
    exit 1
  fi
  "$PYTHON" -m venv .venv
fi
if ! supported .venv/bin/python; then
  echo "run.sh: .venv uses $(.venv/bin/python -V 2>&1); Python 3.11+ is required. Delete .venv and retry." >&2
  exit 1
fi
.venv/bin/pip install --quiet -r requirements.txt
exec .venv/bin/uvicorn app.main:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8000}"
