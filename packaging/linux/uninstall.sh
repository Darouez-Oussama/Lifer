#!/bin/bash
# Removes the Lifer app, its menu entry and its background reminder helper.
# Your data in ~/.local/share/Lifer is kept.
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
PIDF="$DATA/Lifer/notifier.pid"
[ -f "$PIDF" ] && kill "$(cat "$PIDF")" 2>/dev/null
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/lifer-notifier.desktop"
rm -rf "$HOME/.local/opt/Lifer" "$HOME/.local/bin/lifer" "$HOME/.local/share/applications/lifer.desktop"
echo "Lifer removed. Your data is still in $DATA/Lifer"
