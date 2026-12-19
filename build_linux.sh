#!/bin/bash
# Builds the Linux desktop app into dist/linux/ (one executable, no system packages needed).
set -e
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt; }
.venv/bin/pip install -q pyinstaller
VERSION=$(sed -n 's/^version *= *"\(.*\)"/\1/p' pyproject.toml | head -1)
rm -rf build/pack dist/linux/Lifer
.venv/bin/flet pack src/main.py --name Lifer --icon "$PWD/src/assets/icon.png" \
  --add-data "$PWD/src/assets:assets" --add-data "$PWD/src/lifer/business/fonts:lifer/business/fonts" \
  --distpath dist/linux \
  --product-name Lifer --product-version "$VERSION" -y -- --workpath build/pack --specpath build/pack
rm -f dist/linux/Lifer.desktop
cp src/assets/icon.png dist/linux/Lifer.png
cp packaging/linux/install.sh packaging/linux/uninstall.sh dist/linux/   # flet pack wipes dist/linux
echo "Built dist/linux/Lifer $VERSION. Install it in the app menu with: dist/linux/install.sh"
