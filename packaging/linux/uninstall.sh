#!/bin/bash
# Removes the Lifer app (and an older Momentum install) and its menu entry.
# Your data in ~/.local/share/Lifer (or ~/.local/share/Momentum) is kept.
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
for PIDF in "$DATA/Lifer/notifier.pid" "$DATA/Momentum/notifier.pid"; do
  [ -f "$PIDF" ] && kill "$(cat "$PIDF")" 2>/dev/null
done
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/lifer-notifier.desktop" \
      "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/momentum-notifier.desktop"
rm -rf "$HOME/.local/opt/Lifer" "$HOME/.local/bin/lifer" "$HOME/.local/share/applications/lifer.desktop" \
       "$HOME/.local/opt/Momentum" "$HOME/.local/bin/momentum" "$HOME/.local/share/applications/momentum.desktop"
echo "Lifer removed. Your data is still in $DATA/Lifer (or $DATA/Momentum)"
