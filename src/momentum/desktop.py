"""Desktop (Linux) background notifier: autostart entry and process control.

The helper is the app itself started as `Lifer --notifier`: it reads the same database and sends
system notifications while the window is closed. It starts at login through an XDG autostart file."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .db import data_dir
from .reminders import _alive

AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "lifer-notifier.desktop"
OLD_AUTOSTART_NAME = "momentum-notifier.desktop"  # before the app was renamed to Lifer


def supported() -> bool:
    return sys.platform.startswith("linux")


def command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--notifier"]
    main = Path(__file__).resolve().parent.parent / "main.py"
    return [sys.executable, str(main), "--notifier"]


def running() -> bool:
    return _alive(data_dir() / "notifier.pid")


def _old_autostart() -> Path:
    return AUTOSTART.with_name(OLD_AUTOSTART_NAME)


def adopt_old_autostart() -> None:
    """Replace the reminder helper's autostart entry from the Momentum days with a Lifer one."""
    old = _old_autostart()
    if not old.exists():
        return
    if not AUTOSTART.exists():
        enable(start_now=False)
    old.unlink(missing_ok=True)


def enabled() -> bool:
    adopt_old_autostart()
    return AUTOSTART.exists()


def _quote(a: str) -> str:
    return '"' + a.replace("\\", "\\\\").replace('"', '\\"') + '"' if any(c in a for c in ' "\\') else a


def enable(start_now: bool = True) -> None:
    AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
    env = f"env MOMENTUM_DATA={_quote(os.environ['MOMENTUM_DATA'])} " if os.environ.get("MOMENTUM_DATA") else ""
    AUTOSTART.write_text(
        "[Desktop Entry]\nType=Application\nName=Lifer reminders\n"
        "Comment=Notifications for your work sessions, plan and deadlines\n"
        f"Exec={env}{' '.join(_quote(a) for a in command())}\n"
        "Terminal=false\nNoDisplay=true\nX-GNOME-Autostart-enabled=true\n")
    if start_now:
        start()


def disable() -> None:
    AUTOSTART.unlink(missing_ok=True)
    _old_autostart().unlink(missing_ok=True)
    stop()


def start() -> bool:
    if running():
        return True
    try:
        subprocess.Popen(command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        return True
    except OSError:
        return False


def stop() -> None:
    pid_file = data_dir() / "notifier.pid"
    if not _alive(pid_file):
        return
    try:
        os.kill(int(pid_file.read_text().strip()), 15)
    except (OSError, ValueError):
        pass


def write_app_pid() -> None:
    """Tell the background helper the app is open (it then leaves cloud sync to the app)."""
    try:
        (data_dir() / "app.pid").write_text(str(os.getpid()))
    except OSError:
        return
    import atexit
    atexit.register(remove_app_pid)


def remove_app_pid() -> None:
    """On exit: remove app.pid, if it is still ours (a second window may have written its own)."""
    f = data_dir() / "app.pid"
    try:
        if f.read_text().strip() == str(os.getpid()):
            f.unlink()
    except (OSError, ValueError):
        pass
