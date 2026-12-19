#!/bin/bash
# Installs Lifer for the current user (no sudo): app menu entry + icon + `lifer` command.
# Run it again to update. Your data stays in ~/.local/share/Lifer (uninstalling does not delete it).
# Lifer used to be called Momentum: an old Momentum install is replaced, and its data folder
# (~/.local/share/Momentum) is taken over by Lifer the first time it starts.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/opt/Lifer"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
AUTO="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"

stop_helper() {  # stop a running reminder helper (its pid file is in the data folder)
  local pidf="$1"
  if [ -f "$pidf" ] && kill -0 "$(cat "$pidf")" 2>/dev/null; then
    kill "$(cat "$pidf")" 2>/dev/null || true
    sleep 1
  fi
}

# ---- replace the old Momentum install, if any (its data is kept) ----
stop_helper "$DATA/Momentum/notifier.pid"
rm -f "$AUTO/momentum-notifier.desktop" "$HOME/.local/share/applications/momentum.desktop" \
      "$HOME/.local/bin/momentum"
rm -rf "$HOME/.local/opt/Momentum"

# ---- install Lifer ----
mkdir -p "$APP" "$HOME/.local/share/applications" "$HOME/.local/bin" "$AUTO"
cp "$HERE/Lifer" "$APP/.Lifer.new"     # copy then rename: works even while the app is open
chmod +x "$APP/.Lifer.new"
mv -f "$APP/.Lifer.new" "$APP/Lifer"
cp "$HERE/Lifer.png" "$APP/lifer.png"
ln -sf "$APP/Lifer" "$HOME/.local/bin/lifer"
cat > "$HOME/.local/share/applications/lifer.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Lifer
Comment=Life planner: grand tasks, locked sessions, daily reports, rewards
Exec="$APP/Lifer"
Icon=$APP/lifer.png
Terminal=false
Categories=Office;ProjectManagement;
DESK
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

# Background reminders: started at login, they notify even when the window is closed.
cat > "$AUTO/lifer-notifier.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Lifer reminders
Comment=Notifications for your work sessions, plan and deadlines
Exec="$APP/Lifer" --notifier
Terminal=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
DESK
stop_helper "$DATA/Lifer/notifier.pid"   # restart the helper with the new version
setsid "$APP/Lifer" --notifier >/dev/null 2>&1 < /dev/null &
echo "Lifer installed. Open it from the app menu, or run: lifer"
echo "Reminders run in the background (turn them off in Settings → Notifications)."
