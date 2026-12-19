"""Habits and recurring tasks: "Read 30 min every day", "Gym 3x a week"."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from .db import Database, d2s, s2d
from .i18n import E_, _

WEEK_REWARD = 10  # credits when a habit reaches its weekly target


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def habits(db: Database, include_archived: bool = False) -> list[dict]:
    rows = db.q("SELECT * FROM habits %s ORDER BY position, id" % ("" if include_archived else "WHERE active=1"))
    return [dict(r) for r in rows]


def create_habit(db: Database, title: str, per_week: int = 7, icon: str = "REPEAT_ROUNDED", color: int = 0) -> int:
    title = title.strip()
    if not title:
        raise ValueError(_("Give the habit a name."))
    pos = db.scalar("SELECT COALESCE(MAX(position),0)+1 FROM habits", default=1)
    return db.x("INSERT INTO habits(title, per_week, icon, color, position) VALUES(?,?,?,?,?)",
                (title, max(1, min(7, int(per_week))), icon, color, pos))


def update_habit(db: Database, hid: int, **f) -> None:
    allowed = {"title", "per_week", "icon", "color", "active"}
    sets = [(k, v) for k, v in f.items() if k in allowed]
    if sets:
        db.x(f"UPDATE habits SET {', '.join(k + '=?' for k, _v in sets)} WHERE id=?", [v for _k, v in sets] + [hid])


def delete_habit(db: Database, hid: int) -> None:
    with db.tx() as c:
        c.execute("DELETE FROM habit_checks WHERE habit_id=?", (hid,))
        c.execute("DELETE FROM habits WHERE id=?", (hid,))


def checked_days(db: Database, hid: int, since: date) -> set[date]:
    return {s2d(r["day"]) for r in db.q("SELECT day FROM habit_checks WHERE habit_id=? AND day>=?",
                                        (hid, d2s(since)))}


def toggle(db: Database, hid: int, day: Optional[date] = None) -> tuple[bool, int]:
    """Check / uncheck a habit for a day (today or yesterday). Returns (checked, credits earned)."""
    from . import tracking
    day = day or date.today()
    if day > date.today() or (date.today() - day).days > 1:
        raise ValueError(_("You can check a habit for today or yesterday only."))
    h = db.one("SELECT * FROM habits WHERE id=?", (hid,))
    if not h:
        return False, 0
    ws = week_start(day)
    key = f"habit:{hid}:{d2s(ws)}"
    if db.one("SELECT 1 FROM habit_checks WHERE habit_id=? AND day=?", (hid, d2s(day))):
        db.x("DELETE FROM habit_checks WHERE habit_id=? AND day=?", (hid, d2s(day)))
        if len(checked_days(db, hid, ws) & _week(ws)) < h["per_week"]:
            db.x("DELETE FROM reward_ledger WHERE key=?", (key,))
        return False, 0
    db.x("INSERT OR IGNORE INTO habit_checks(habit_id, day) VALUES(?,?)", (hid, d2s(day)))
    earned = 0
    if len(checked_days(db, hid, ws) & _week(ws)) >= h["per_week"] and \
            not db.one("SELECT 1 FROM reward_ledger WHERE key=?", (key,)):
        tracking._award(db, day, WEEK_REWARD, E_("Habit “{0}”: weekly target reached", h["title"]), key)
        earned = WEEK_REWARD
    return True, earned


def _week(ws: date) -> set[date]:
    return {ws + timedelta(days=i) for i in range(7)}


def status(db: Database, h: dict, today: Optional[date] = None) -> dict:
    """done_today, done_yesterday, this week's count, streak (days for daily habits, weeks otherwise)."""
    today = today or date.today()
    days = checked_days(db, h["id"], today - timedelta(days=400))
    ws = week_start(today)
    week = len(days & _week(ws))
    if h["per_week"] >= 7:
        d = today if today in days else today - timedelta(days=1)
        streak = 0
        while d in days:
            streak += 1
            d -= timedelta(days=1)
        unit = "day"
    else:
        streak = 1 if week >= h["per_week"] else 0
        w = ws - timedelta(days=7)
        while len(days & _week(w)) >= h["per_week"]:
            streak += 1
            w -= timedelta(days=7)
        unit = "week"
    last7 = [(today - timedelta(days=6 - i)) in days for i in range(7)]
    return {"today": today in days, "yesterday": (today - timedelta(days=1)) in days, "week": week,
            "streak": streak, "unit": unit, "last7": last7}


def week_summary(db: Database, start: date) -> list[dict]:
    out = []
    for h in habits(db):
        n = len(checked_days(db, h["id"], start) & _week(start))
        out.append({"title": h["title"], "done": n, "target": h["per_week"]})
    return out


def due_today(db: Database) -> list[dict]:
    """Active habits not yet checked today whose weekly target is not reached."""
    out = []
    for h in habits(db):
        st = status(db, h)
        if not st["today"] and st["week"] < h["per_week"]:
            out.append(h)
    return out
