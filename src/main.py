"""Lifer — life planner.

Run:   python src/main.py            (desktop window)
       python src/main.py --demo     (sample data in a separate database)
       python src/main.py --notifier (background desktop reminders, no window)
Build: see docs/BUILDING.md (Linux, Windows and Android).
"""
import os
import sys
from pathlib import Path

HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))  # PyInstaller bundle or src/
sys.path.insert(0, str(HERE))

DEMO = "--demo" in sys.argv
if DEMO:
    os.environ["LIFER_DATA"] = str((Path.home() / ".local" / "share" / "Lifer-demo")
                                      if getattr(sys, "frozen", False) else HERE.parent / "data" / "demo")

if "--notifier" in sys.argv:  # background reminders: no window, no Flet
    from lifer.reminders import run_notifier
    run_notifier(icon=str(HERE / "assets" / "icon.png"), once="--once" in sys.argv)
    sys.exit(0)

import flet as ft  # noqa: E402

from lifer.accounts import AccountBook  # noqa: E402
from lifer.ui.app import App  # noqa: E402

_book = None


def get_book() -> AccountBook:
    global _book
    if _book is None:
        _book = AccountBook()
        if DEMO:
            from lifer.demo import seed_accounts
            seed_accounts(_book)
    return _book


def main(page: ft.Page):
    App(page, get_book()).welcome()


if __name__ == "__main__":
    ft.run(main, assets_dir=str(HERE / "assets") if getattr(sys, "frozen", False) else "assets")
