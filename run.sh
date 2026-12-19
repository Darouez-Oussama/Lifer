#!/usr/bin/env bash
# Lifer launcher.
#   ./run.sh          desktop app
#   ./run.sh --demo   desktop app with sample data (separate database)
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/python src/main.py "$@"
