"""Lifer — life planner.

Run:   python src/main.py            (desktop window)
       python src/main.py --demo     (sample data in a separate database)
       python src/main.py --notifier (background desktop reminders, no window)
Build: see README (native Linux app and Android APK).
"""
import os
import sys
from pathlib import Path

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))  # PyInstaller bundle or src/
sys.path.insert(0, str(HERE))

DEMO = "--demo" in sys.argv
if DEMO:
    os.environ["MOMENTUM_DATA"] = str((Path.home() / ".local" / "share" / "Lifer-demo")
                                      if getattr(sys, "frozen", False) else HERE.parent / "data" / "demo")

if "--notifier" in sys.argv:  # background reminders: no window, no Flet
    from momentum.reminders import run_notifier
    run_notifier(icon=str(HERE / "assets" / "icon.png"), once="--once" in sys.argv)
    sys.exit(0)

import flet as ft  # noqa: E402

from momentum.db import Database  # noqa: E402
from momentum.ui.app import App  # noqa: E402
from momentum.ui.onboarding import maybe_onboard  # noqa: E402
from momentum.ui.recap import maybe_recap  # noqa: E402

_db = None


def get_db() -> Database:
    global _db
    if _db is None:
        _db = Database()
        if DEMO:
            from momentum.demo import seed
            seed(_db)
    return _db


def main(page: ft.Page):
    app = App(page, get_db())
    maybe_onboard(app)
    if not maybe_recap(app):
        app.first_badges()


if __name__ == "__main__":
    ft.run(main, assets_dir=str(HERE / "assets") if getattr(sys, "frozen", False) else "assets")
