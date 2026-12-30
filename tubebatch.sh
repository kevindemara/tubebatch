#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ ! -x "$SCRIPT_DIR/.venv/bin/python" ]; then
  echo "Setting up Python environment..." >&2
  python3 -m venv "$SCRIPT_DIR/.venv" >&2
  "$SCRIPT_DIR/.venv/bin/python" -m pip install --upgrade pip >&2
  "$SCRIPT_DIR/.venv/bin/pip" install -r "$SCRIPT_DIR/requirements.txt" >&2
fi

exec "$SCRIPT_DIR/.venv/bin/python" "$SCRIPT_DIR/cli.py" "$@"
