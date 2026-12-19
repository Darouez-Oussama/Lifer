"""Planning helpers: exception days, schedule warnings, time blocks, focus timer, smart estimates,
at-risk goals, weekly review, savings goal and energy."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from .db import Database, d2s, now_s, s2d
from .planner import Capacity, Projection, get_plan, minutes_of, replan_today
from .tasks import Task, Tree, update_task
from .i18n import E_, _, N_, dt

# ---------------------------------------------------------------------------
# exception days
# ---------------------------------------------------------------------------
EXCEPTION_KINDS = {
    "sick": (N_("Sick day"), "SICK_ROUNDED"),
    "holiday": (N_("Holiday"), "BEACH_ACCESS_ROUNDED"),
    "exam": (N_("Exam day"), "SCHOOL_ROUNDED"),
    "other": (N_("Day off"), "EVENT_BUSY_ROUNDED"),
}


def exception_limit(db: Database) -> int:
    try:
        return max(0, int(db.get_setting("exception_per_month") or 2))
    except ValueError:
        return 2


def exceptions_used(db: Database, month: date) -> int:
    return db.scalar("SELECT count(*) FROM exception_days WHERE substr(day,1,7)=?", (month.strftime("%Y-%m"),),
                     default=0)


def exception_of(db: Database, day: date) -> Optional[dict]:
    r = db.one("SELECT * FROM exception_days WHERE day=?", (d2s(day),))
    return dict(r) if r else None


def list_exceptions(db: Database, since: Optional[date] = None) -> list[dict]:
    since = since or (date.today() - timedelta(days=60))
    return [dict(r) for r in db.q("SELECT * FROM exception_days WHERE day>=? ORDER BY day", (d2s(since),))]


def add_exception(db: Database, day: date, kind: str = "other", note: str = "") -> None:
    if day < date.today():
        raise ValueError(_("Past days are locked: an exception day can only be today or later."))
    if exception_of(db, day):
        raise ValueError(_("That day is already an exception day."))
    if db.one("SELECT 1 FROM daily_reports WHERE day=?", (d2s(day),)):
        raise ValueError(_("That day is already scored."))
    limit = exception_limit(db)
    if exceptions_used(db, day) >= limit:
        raise ValueError(_('You already used all your exception days for {0} ({1}). They reset next month.', dt(day, '%B'), limit))
    db.x("INSERT INTO exception_days(day, kind, note) VALUES(?,?,?)", (d2s(day), kind, note.strip()))
    if day == date.today():
        replan_today(db)


def remove_exception(db: Database, day: date) -> None:
    if day < date.today():
        raise ValueError(_("Past days are locked."))
    db.x("DELETE FROM exception_days WHERE day=?", (d2s(day),))
    if day == date.today():
        db.x("DELETE FROM daily_plan_meta WHERE day=?", (d2s(day),))
        db.x("DELETE FROM daily_plans WHERE day=?", (d2s(day),))
        replan_today(db)


# ---------------------------------------------------------------------------
# schedule ending
# ---------------------------------------------------------------------------
def schedule_status(db: Database, warn_days: int = 3) -> dict:
    """{'state': 'none'|'ending'|'ok', 'ends': date|None, 'days_left': int|None}"""
    today = date.today()
    last_end = s2d(db.scalar("SELECT MAX(end_date) FROM schedule_plans"))
    if not last_end or last_end < today:
        return {"state": "none", "ends": last_end, "days_left": None}
    left = (last_end - today).days
    return {"state": "ending" if left <= warn_days else "ok", "ends": last_end, "days_left": left}


# ---------------------------------------------------------------------------
# time blocks: today's plan placed into today's sessions
# ---------------------------------------------------------------------------
@dataclass
class Block:
    task: Task
    start: int   # minutes from midnight
    end: int

    @property
    def minutes(self) -> int:
        return self.end - self.start


def day_order(db: Database, day: date) -> list[int]:
    """The order you dragged today's plan into (empty: the default order)."""
    raw = db.get_setting(f"daily_order_{d2s(day)}")
    return [int(x) for x in raw.split(",") if x.strip().isdigit()] if raw else []


def set_day_order(db: Database, day: date, ids: list[int]) -> None:
    db.set_setting(f"daily_order_{d2s(day)}", ",".join(str(i) for i in ids))


def forget_old_orders(db: Database, keep_days: int = 7) -> None:
    db.x("DELETE FROM settings WHERE key LIKE 'daily_order_%' AND key < ?",
         (f"daily_order_{d2s(date.today() - timedelta(days=keep_days))}",))


def plan_sort_key(db: Database, day: date, tree: Tree):
    """Sort key for a day's tasks: your dragged order first, then deadline, priority and id."""
    rank = {tid: i for i, tid in enumerate(day_order(db, day))}
    far = date.max

    def key(t: Task):
        return (rank.get(t.id, len(rank)), t.eff_due or far, t.priority, t.id)
    return key


def time_blocks(db: Database, day: Optional[date] = None, tree: Optional[Tree] = None,
                capacity: Optional[Capacity] = None, from_now: bool = True) -> list[Block]:
    day = day or date.today()
    tree = tree or Tree(db)
    capacity = capacity or Capacity(db)
    plan = get_plan(db, day) or {}
    slots = capacity.slots(day)
    if not plan or not slots:
        return []
    worked = {r["task_id"]: r["m"] for r in
              db.q("SELECT task_id, SUM(minutes) m FROM work_logs WHERE day=? GROUP BY task_id", (d2s(day),))}
    todo = []
    for tid, m in plan.items():
        t = tree.get(tid)
        if not t or t.done:
            continue
        left = m - worked.get(tid, 0)
        if left >= 5:
            todo.append([t, left])
    order = plan_sort_key(db, day, tree)
    todo.sort(key=lambda x: order(x[0]))
    now = minutes_of(datetime.now()) if (from_now and day == date.today()) else 0
    blocks: list[Block] = []
    i = 0
    for s in slots:
        cur = max(s.start, now)
        while cur < s.end and i < len(todo):
            t, left = todo[i]
            take = min(left, s.end - cur)
            if take < 5:
                break
            blocks.append(Block(t, cur, cur + take))
            cur += take
            todo[i][1] -= take
            if todo[i][1] < 5:
                i += 1
    return blocks


# ---------------------------------------------------------------------------
# focus timer (kept in settings so it survives closing the app)
# ---------------------------------------------------------------------------
def timer_state(db: Database) -> Optional[tuple[int, datetime]]:
    tid, started = db.get_setting("timer_task"), db.get_setting("timer_started")
    if not tid or not started:
        return None
    try:
        return int(tid), datetime.fromisoformat(started)
    except ValueError:
        return None


def timer_minutes(started: datetime) -> int:
    return max(0, int((datetime.now() - started).total_seconds() // 60))


POMO_WORK, POMO_BREAK = 25, 5


def pomodoro_enabled(db: Database) -> bool:
    return db.get_setting("pomodoro") == "1"


def timer_is_pomodoro(db: Database) -> bool:
    return db.get_setting("timer_mode") == "pomodoro"


def pomodoro_phase(secs: int, work: int = POMO_WORK, rest: int = POMO_BREAK) -> tuple[str, int, int, float]:
    """(phase 'work' | 'break', round number from 1, seconds left in the phase, fraction of the phase done)."""
    cycle = (work + rest) * 60
    n, pos = divmod(max(0, secs), cycle)
    if pos < work * 60:
        return "work", n + 1, work * 60 - pos, pos / (work * 60)
    pos -= work * 60
    return "break", n + 1, rest * 60 - pos, pos / (rest * 60)


def pomodoro_work_minutes(secs: int, work: int = POMO_WORK, rest: int = POMO_BREAK) -> int:
    """Minutes of focus in `secs` of pomodoro time: the breaks are left out."""
    n, pos = divmod(max(0, secs), (work + rest) * 60)
    return n * work + min(work, pos // 60)


def start_timer(db: Database, task_id: int) -> bool:
    """Start timing a task. Checks in automatically. Returns True if a check-in happened."""
    from . import tracking
    checked_in = False
    if not tracking.open_session(db):
        tracking.check_in(db)
        checked_in = True
    db.set_setting("timer_task", task_id)
    db.set_setting("timer_started", now_s())
    db.set_setting("timer_mode", "pomodoro" if pomodoro_enabled(db) else "")
    return checked_in


def stop_timer(db: Database) -> Optional[tuple[int, int]]:
    """Stop the timer. Returns (task_id, minutes) to log, or None."""
    st = timer_state(db)
    db.set_setting("timer_task", "")
    db.set_setting("timer_started", "")
    if not st:
        return None
    tid, started = st
    if started.date() != date.today():  # ran past midnight: only today's part can still be logged
        started = datetime.combine(date.today(), datetime.min.time())
    secs = max(0, int((datetime.now() - started).total_seconds()))
    mins = pomodoro_work_minutes(secs) if timer_is_pomodoro(db) else secs // 60
    db.set_setting("timer_mode", "")
    return tid, min(mins, 16 * 60)


# ---------------------------------------------------------------------------
# smart estimates
# ---------------------------------------------------------------------------
def estimate_ratio(tree: Tree, min_tasks: int = 5) -> Optional[float]:
    """Actual / estimated time over finished leaf tasks that have logged work."""
    done = [t for t in tree.leaves() if t.done and t.own_logged > 0 and t.est_minutes > 0]
    if len(done) < min_tasks:
        return None
    return sum(t.own_logged for t in done) / sum(t.est_minutes for t in done)


def estimate_suggestion(db: Database, tree: Optional[Tree] = None) -> Optional[dict]:
    """Suggest scaling the estimates of open tasks when you are consistently off."""
    tree = tree or Tree(db)
    ratio = estimate_ratio(tree)
    if ratio is None or 0.85 <= ratio <= 1.15:
        return None
    dismissed = db.get_setting("est_dismissed")
    if dismissed:
        try:
            r0, when = dismissed.split("@")
            if abs(float(r0) - ratio) < 0.1 and (date.today() - date.fromisoformat(when)).days < 21:
                return None
        except ValueError:
            pass
    changes = []
    for t in tree.leaves():
        if t.done or t.est_minutes <= 0:
            continue
        new = max(t.own_logged + 15, int(round(t.est_minutes * ratio / 5.0)) * 5, 5)
        if abs(new - t.est_minutes) >= 5:
            changes.append((t, t.est_minutes, new))
    if not changes:
        return None
    return {"ratio": ratio, "changes": changes,
            "before": sum(c[1] for c in changes), "after": sum(c[2] for c in changes)}


def apply_estimates(db: Database, changes: list[tuple[Task, int, int]]) -> None:
    for t, _old, new in changes:
        update_task(db, t.id, est_minutes=new)
    db.set_setting("est_dismissed", "")


def dismiss_estimates(db: Database, ratio: float) -> None:
    db.set_setting("est_dismissed", f"{ratio:.2f}@{date.today().isoformat()}")


# ---------------------------------------------------------------------------
# goals at risk
# ---------------------------------------------------------------------------
def risk_info(db: Database, root: Task, proj: Projection, capacity: Capacity) -> Optional[dict]:
    """How late a goal will be and what would fix it."""
    state, slack = proj.health(root)
    if state not in ("at_risk", "overdue") or not root.due:
        return None
    today = date.today()
    leaf_ids = {t.id for t in root.leaves() if not t.done}
    overflow = sum(m for d, alloc in proj.daily.items() if d > root.due
                   for tid, m in alloc.items() if tid in leaf_ids)
    overflow += sum(t.remaining for t in root.leaves() if t.id in proj.unfinished)
    days = capacity.workdays(today, root.due) if root.due >= today else 0
    finish = proj.finish_of(root)
    extensions = db.scalar("SELECT count(*) FROM deadline_changes WHERE task_id=?", (root.id,), default=0)
    drop = sorted((t for t in root.leaves() if not t.done and t.remaining > 0), key=lambda t: -t.remaining)[:3]
    return {
        "state": state, "late_days": -slack if slack is not None else None, "finish": finish,
        "overflow": overflow, "extra_per_day": int(math.ceil(overflow / days)) if days else None,
        "suggested_due": (finish + timedelta(days=max(1, int(((finish - today).days) * 0.1))))
        if finish else root.due + timedelta(days=7),
        "extensions": extensions, "drop": drop,
    }


def extend_deadline(db: Database, task_id: int, new_due: date, reason: str = "") -> None:
    t = Tree(db).get(task_id)
    if not t:
        return
    db.x("INSERT INTO deadline_changes(task_id, old_due, new_due, reason) VALUES(?,?,?,?)",
         (task_id, d2s(t.due) if t.due else None, d2s(new_due), reason))
    update_task(db, task_id, due=new_due, manual=True)


# ---------------------------------------------------------------------------
# weekly review
# ---------------------------------------------------------------------------
def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def week_review(db: Database, start: date) -> dict:
    from . import tracking
    end = start + timedelta(days=6)
    today = date.today()
    days = []
    for i in range(7):
        d = start + timedelta(days=i)
        if d > today:
            days.append({"day": d, "score": None, "planned": 0, "worked": 0, "future": True})
            continue
        rep = tracking.get_report(db, d)
        days.append({"day": d, "score": rep.get("score"), "planned": rep.get("planned", 0),
                     "worked": rep.get("worked", 0), "exception": rep.get("exception"), "future": False})
    scored = [x["score"] for x in days if x["score"] not in (None, -1)]
    tree = Tree(db)
    logged = {r["task_id"]: r["m"] for r in db.q(
        "SELECT task_id, SUM(minutes) m FROM work_logs WHERE day BETWEEN ? AND ? GROUP BY task_id",
        (d2s(start), d2s(end)))}
    goals = []
    for r in tree.roots:
        mins = sum(logged.get(t.id, 0) for t in r.walk())
        finished = [t for t in r.walk() if t.done and t.completed_day and start <= t.completed_day <= end]
        if mins or finished or not r.done:
            goals.append({"task": r, "minutes": mins, "finished": len(finished)})
    goals.sort(key=lambda g: -g["minutes"])
    earned = db.scalar("SELECT SUM(amount) FROM reward_ledger WHERE amount>0 AND day BETWEEN ? AND ?",
                       (d2s(start), d2s(end)), default=0)
    spent = -db.scalar("SELECT SUM(amount) FROM reward_ledger WHERE amount<0 AND day BETWEEN ? AND ?",
                       (d2s(start), d2s(end)), default=0)
    from . import habits
    hab = habits.week_summary(db, start)
    nxt = start + timedelta(days=7)
    cap = Capacity(db)
    return {
        "start": start, "end": end, "days": days,
        "avg_score": round(sum(scored) / len(scored)) if scored else None,
        "planned": sum(x["planned"] for x in days), "worked": sum(x["worked"] for x in days),
        "best": max((x for x in days if x["score"] not in (None, -1)), key=lambda x: x["score"], default=None),
        "goals": goals, "earned": earned, "spent": spent,
        "tasks_finished": sum(g["finished"] for g in goals),
        "habits": hab,
        "next_week_locked": all(cap.has_plan(nxt + timedelta(days=i)) for i in range(7)),
        "done": db.get_setting(f"review_{d2s(start)}") == "1",
    }


def complete_review(db: Database, start: date) -> int:
    """Mark the weekly review as done. Returns the credits earned (once per week)."""
    from . import tracking
    key = f"review_{d2s(start)}"
    if db.get_setting(key) == "1":
        return 0
    db.set_setting(key, "1")
    tracking._award(db, date.today(), 15, E_("Weekly review of {0}", d2s(start)), f"review:{d2s(start)}")
    return 15


def review_due(db: Database) -> Optional[date]:
    """Week to review: on Sunday the current week, Monday-Tuesday the previous one (if not done)."""
    today = date.today()
    if today.weekday() == 6:
        ws = week_start(today)
    elif today.weekday() <= 1:
        ws = week_start(today) - timedelta(days=7)
    else:
        return None
    if db.get_setting(f"review_{d2s(ws)}") == "1":
        return None
    if not db.one("SELECT 1 FROM work_logs WHERE day BETWEEN ? AND ? LIMIT 1",
                  (d2s(ws), d2s(ws + timedelta(days=6)))):
        return None
    return ws


# ---------------------------------------------------------------------------
# savings goal
# ---------------------------------------------------------------------------
def savings(db: Database) -> Optional[dict]:
    from . import tracking
    rid = db.get_setting("saving_for")
    if not rid:
        return None
    r = db.one("SELECT * FROM reward_catalog WHERE id=? AND active=1", (rid,))
    if not r:
        return None
    bal = tracking.balance(db)
    return {"reward": dict(r), "balance": bal, "pct": min(1.0, bal / r["cost"]) if r["cost"] else 1.0,
            "left": max(0, r["cost"] - bal)}


def set_savings(db: Database, reward_id: Optional[int]) -> None:
    db.set_setting("saving_for", reward_id or "")


# ---------------------------------------------------------------------------
# energy at check-out
# ---------------------------------------------------------------------------
def set_energy(db: Database, session_id: int, energy: int) -> None:
    db.x("UPDATE work_sessions SET energy=? WHERE id=?", (max(1, min(5, int(energy))), session_id))


def last_closed_session(db: Database):
    return db.one("SELECT * FROM work_sessions WHERE ended_at IS NOT NULL ORDER BY ended_at DESC LIMIT 1")


def energy_profile(db: Database, days: int = 60) -> dict:
    """Average energy by part of day and by weekday (1-5)."""
    since = d2s(date.today() - timedelta(days=days))
    rows = db.q("SELECT started_at, energy FROM work_sessions WHERE energy IS NOT NULL AND day>=?", (since,))
    parts = {"Morning": [], "Afternoon": [], "Evening": []}
    wd = [[] for _i in range(7)]
    for r in rows:
        t = datetime.fromisoformat(r["started_at"])
        part = "Morning" if t.hour < 12 else "Afternoon" if t.hour < 17 else "Evening"
        parts[part].append(r["energy"])
        wd[t.weekday()].append(r["energy"])
    avg = lambda xs: (sum(xs) / len(xs)) if xs else None  # noqa: E731
    return {"count": len(rows), "parts": {k: avg(v) for k, v in parts.items()},
            "weekdays": [avg(x) for x in wd]}
