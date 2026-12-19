"""Automatic daily backup of the local database (keeps the last 14)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from .db import Database

KEEP = 14
PREFIX = "auto-"


def backup_dir(db: Database) -> Path:
    d = Path(db.path).parent / "backups"
    d.mkdir(exist_ok=True)
    return d


def auto_backup(db: Database, keep: int = KEEP) -> Path | None:
    """Make today's backup if it doesn't exist yet, then prune old automatic ones."""
    if db.path == ":memory:":
        return None
    folder = backup_dir(db)
    dst = folder / f"{PREFIX}{date.today().isoformat()}.db"
    made = None
    if not dst.exists():
        tmp = dst.with_suffix(".tmp")
        db.backup_to(tmp)
        tmp.replace(dst)
        made = dst
    autos = sorted(folder.glob(f"{PREFIX}*.db"))
    for old in autos[:-keep]:
        old.unlink(missing_ok=True)
    return made


def list_backups(db: Database) -> list[Path]:
    return sorted(backup_dir(db).glob("*.db"), reverse=True)
