"""Quick-capture inbox and notes / links attached to tasks."""
from __future__ import annotations

import re
from typing import Optional

from .db import Database
from .i18n import _


# ---- inbox ------------------------------------------------------------------
def inbox(db: Database) -> list[dict]:
    return [dict(r) for r in db.q("SELECT * FROM inbox ORDER BY id DESC")]


def inbox_count(db: Database) -> int:
    return db.scalar("SELECT count(*) FROM inbox", default=0)


def capture(db: Database, text: str) -> int:
    text = (text or "").strip()
    if not text:
        raise ValueError(_("Type something to capture."))
    return db.x("INSERT INTO inbox(text) VALUES(?)", (text[:500],))


def discard(db: Database, item_id: int) -> Optional[dict]:
    """Remove an inbox item; returns the row so restore can undo it."""
    row = db.one("SELECT * FROM inbox WHERE id=?", (item_id,))
    db.x("DELETE FROM inbox WHERE id=?", (item_id,))
    return dict(row) if row else None


def restore(db: Database, row: Optional[dict]) -> None:
    if row:
        cols = list(row)
        db.x(f"INSERT OR IGNORE INTO inbox({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
             [row[k] for k in cols])


# ---- task notes & links ------------------------------------------------------
_URL = re.compile(r"^(https?://|www\.)\S+$|^[\w-]+(\.[\w-]+)+(/\S*)?$", re.I)


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    if not _URL.match(url):
        raise ValueError(_("That doesn't look like a link (example: https://example.com)."))
    return url if re.match(r"^https?://", url, re.I) else "https://" + url


def notes_of(db: Database, task_id: int) -> list[dict]:
    return [dict(r) for r in db.q("SELECT * FROM task_notes WHERE task_id=? ORDER BY id", (task_id,))]


def note_counts(db: Database) -> dict[int, int]:
    return {r["task_id"]: r["n"] for r in db.q("SELECT task_id, count(*) n FROM task_notes GROUP BY task_id")}


def add_note(db: Database, task_id: int, text: str = "", url: str = "") -> int:
    text, url = (text or "").strip(), normalize_url(url)
    if not text and not url:
        raise ValueError(_("Write a note or paste a link."))
    return db.x("INSERT INTO task_notes(task_id, text, url) VALUES(?,?,?)", (task_id, text[:2000], url))


def delete_note(db: Database, note_id: int) -> None:
    db.x("DELETE FROM task_notes WHERE id=?", (note_id,))
