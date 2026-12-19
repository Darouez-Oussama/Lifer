#!/usr/bin/env bash
# Lifer launcher.
#   ./run.sh          desktop app
#   ./run.sh --demo   desktop app with sample data (separate database)
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
fi
# (re)install when requirements.txt changed since the last install
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  .venv/bin/pip install -q -r requirements.txt && touch .venv/.installed
fi
exec .venv/bin/python src/main.py "$@"
