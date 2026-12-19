"""Badges for milestones and a level from the credits you earned in total.

Unlocked badges are kept in settings (`ach_<key>` = day unlocked), so they sync between devices
and are never taken away again.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Optional

from .db import Database, d2s, s2d
from .i18n import N_


@dataclass(frozen=True)
class Badge:
    key: str
    icon: str
    title: str
    hint: str
    goal: int                            # target of the measure
    measure: Callable[[dict], int]       # facts -> current value


def _facts(db: Database) -> dict:
    """Everything the badges look at, in a handful of queries."""
    f: dict = {}
    f["goals"] = db.scalar("SELECT COUNT(*) FROM tasks WHERE parent_id IS NULL AND deleted=0", (), 0)
    roots_done = db.q("SELECT due_date, completed_at FROM tasks WHERE parent_id IS NULL AND deleted=0 "
                      "AND status='done'")
    f["goals_done"] = len(roots_done)
    f["goals_early"] = sum(1 for r in roots_done if r["due_date"] and r["completed_at"]
                           and r["completed_at"][:10] < r["due_date"])
    f["minutes"] = db.scalar("SELECT SUM(minutes) FROM work_logs", (), 0) or 0
    f["best_score"] = db.scalar("SELECT MAX(score) FROM daily_reports", (), 0) or 0
    best = run = 0
    for r in db.q("SELECT score FROM daily_reports ORDER BY day"):
        if r["score"] == -1:              # exception day: neither breaks nor extends the streak
            continue
        run = run + 1 if r["score"] >= 75 else 0
        best = max(best, run)
    f["best_streak"] = best
    weeks = sorted(s2d(r["key"][7:]) for r in db.q("SELECT key FROM settings WHERE key LIKE 'review_%' AND value='1'")
                   if len(r["key"]) == 17)
    best = run = 0
    prev: Optional[date] = None
    for w in weeks:
        run = run + 1 if prev and w - prev == timedelta(days=7) else 1
        best, prev = max(best, run), w
    f["review_run"] = best
    f["habit_weeks"] = db.scalar("SELECT COUNT(*) FROM reward_ledger WHERE key LIKE 'habit:%'", (), 0)
    f["redeemed"] = db.scalar("SELECT COUNT(*) FROM reward_ledger WHERE amount<0", (), 0)
    return f


BADGES: list[Badge] = [
    Badge("first_goal", "FLAG_ROUNDED", N_("First step"), N_("Create your first grand task"), 1,
          lambda f: f["goals"]),
    Badge("first_done", "EMOJI_EVENTS_ROUNDED", N_("Finisher"), N_("Finish a grand task"), 1,
          lambda f: f["goals_done"]),
    Badge("early", "ROCKET_LAUNCH_ROUNDED", N_("Ahead of time"), N_("Finish a grand task before its deadline"), 1,
          lambda f: f["goals_early"]),
    Badge("streak3", "LOCAL_FIRE_DEPARTMENT_ROUNDED", N_("Warming up"), N_("3 days in a row scoring 75+"), 3,
          lambda f: f["best_streak"]),
    Badge("streak7", "WHATSHOT_ROUNDED", N_("On fire"), N_("7 days in a row scoring 75+"), 7,
          lambda f: f["best_streak"]),
    Badge("streak30", "MILITARY_TECH_ROUNDED", N_("Unstoppable"), N_("30 days in a row scoring 75+"), 30,
          lambda f: f["best_streak"]),
    Badge("hours10", "TIMER_ROUNDED", N_("Ten hours"), N_("Log 10 hours of real work"), 600,
          lambda f: f["minutes"]),
    Badge("hours100", "HOURGLASS_FULL_ROUNDED", N_("Hundred hours"), N_("Log 100 hours of real work"), 6000,
          lambda f: f["minutes"]),
    Badge("perfect", "STAR_ROUNDED", N_("Perfect day"), N_("Score 95 or more in a day"), 95,
          lambda f: f["best_score"]),
    Badge("reviews4", "AUTO_GRAPH_ROUNDED", N_("Reflective"), N_("Do the weekly review 4 weeks in a row"), 4,
          lambda f: f["review_run"]),
    Badge("habit", "REPEAT_ROUNDED", N_("Creature of habit"), N_("Reach a habit's weekly target"), 1,
          lambda f: f["habit_weeks"]),
    Badge("treat", "REDEEM_ROUNDED", N_("Earned it"), N_("Redeem your first reward"), 1,
          lambda f: f["redeemed"]),
]
BY_KEY = {b.key: b for b in BADGES}


def unlocked(db: Database) -> dict[str, date]:
    out = {}
    for r in db.q("SELECT key, value FROM settings WHERE key LIKE 'ach_%' AND value<>''"):
        try:
            out[r["key"][4:]] = s2d(r["value"])
        except ValueError:
            continue
    return out


def check(db: Database, today: Optional[date] = None) -> list[Badge]:
    """Unlock the badges whose milestone is reached; returns the newly unlocked ones."""
    have = unlocked(db)
    if len(have) == len(BADGES):
        return []
    f = _facts(db)
    new = [b for b in BADGES if b.key not in have and b.measure(f) >= b.goal]
    for b in new:
        db.set_setting(f"ach_{b.key}", d2s(today or date.today()))
    return new


def progress(db: Database) -> list[dict]:
    """Every badge with its state, for the Rewards screen."""
    f, have = _facts(db), unlocked(db)
    return [{"badge": b, "on": have.get(b.key), "value": min(b.goal, b.measure(f)),
             "pct": min(1.0, b.measure(f) / b.goal) if b.goal else 1.0} for b in BADGES]


# ---------------------------------------------------------------------------
# level: grows with the credits you earned in total (spending them never lowers it)
# ---------------------------------------------------------------------------
LEVEL_STEP = 60   # credits for level 2; each next level asks a bit more (quadratic)


def level_of(earned: int) -> dict:
    lvl = int(math.sqrt(max(0, earned) / LEVEL_STEP)) + 1
    lo, hi = LEVEL_STEP * (lvl - 1) ** 2, LEVEL_STEP * lvl ** 2
    return {"level": lvl, "from": lo, "to": hi, "pct": (earned - lo) / (hi - lo) if hi > lo else 1.0,
            "left": hi - earned}
