"""Work tracking, locked schedules, daily reports and rewards."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from typing import Optional

from .db import Database, d2s, now_s, s2d
from .planner import Capacity, Slot, ensure_plan, fmt_min, get_plan
from .tasks import Task, Tree, phase_blocker, set_status_raw
from .i18n import E_, _, stored

PUNCTUALITY_GRACE = 10  # minutes
ATTENDANCE_ONLY_CAP = 80  # best score of a day on which nothing was planned


# ---------------------------------------------------------------------------
# locked work schedules
# ---------------------------------------------------------------------------
def schedule_plans(db: Database):
    out = []
    for p in db.q("SELECT * FROM schedule_plans ORDER BY start_date DESC"):
        slots = db.q("SELECT * FROM schedule_slots WHERE plan_id=? ORDER BY weekday,start_min", (p["id"],))
        out.append((p, slots))
    return out


def next_plan_start(db: Database) -> date:
    """A new schedule can only start after every existing one has ended."""
    last = db.scalar("SELECT MAX(end_date) FROM schedule_plans")
    t = date.today()
    if last:
        return max(t, s2d(last) + timedelta(days=1))
    return t


def schedule_started(plan) -> bool:
    """A schedule is locked from its first day on; before that it can be edited or deleted."""
    return s2d(plan["start_date"]) <= date.today()


def _check_schedule(db: Database, start: date, weeks: int, slots: list[tuple[int, int, int, str]],
                    editing: Optional[int] = None) -> date:
    if weeks < 1:
        raise ValueError(_("A schedule must last at least one week."))
    if editing is None:
        if start < next_plan_start(db):
            raise ValueError(_('The new schedule must start on or after {0}.', next_plan_start(db).isoformat()))
    elif start < date.today():
        raise ValueError(_('The new schedule must start on or after {0}.', date.today().isoformat()))
    for wd, a, b, _l in slots:
        if not (0 <= wd <= 6 and 0 <= a < b <= 24 * 60):
            raise ValueError(_("Invalid slot times."))
    # overlapping slots on one weekday are not allowed
    by_wd: dict[int, list] = {}
    for wd, a, b, _l in slots:
        by_wd.setdefault(wd, []).append((a, b))
    for lst in by_wd.values():
        lst.sort()
        for (a1, b1), (a2, b2) in zip(lst, lst[1:]):
            if a2 < b1:
                raise ValueError(_("Two sessions overlap on the same day."))
    end = start + timedelta(days=7 * weeks - 1)
    if editing is not None:
        clash = db.one("SELECT start_date, end_date FROM schedule_plans WHERE id<>? AND start_date<=? AND end_date>=?",
                       (editing, d2s(end), d2s(start)))
        if clash:
            raise ValueError(_('This period overlaps the schedule {0} → {1}.', clash["start_date"], clash["end_date"]))
    return end


def create_schedule(db: Database, start: date, weeks: int, slots: list[tuple[int, int, int, str]],
                    note: str = "") -> int:
    end = _check_schedule(db, start, weeks, slots)
    with db.tx() as c:
        cur = c.execute("INSERT INTO schedule_plans(start_date,end_date,note) VALUES(?,?,?)",
                        (d2s(start), d2s(end), note))
        pid = cur.lastrowid
        c.executemany("INSERT INTO schedule_slots(plan_id,weekday,start_min,end_min,label) VALUES(?,?,?,?,?)",
                      [(pid, wd, a, b, lbl) for wd, a, b, lbl in slots])
    _schedule_changed(db, start)
    return pid


def update_schedule(db: Database, pid: int, start: date, weeks: int, slots: list[tuple[int, int, int, str]],
                    note: str = "") -> None:
    """Change a queued schedule. The database refuses once the schedule has started."""
    end = _check_schedule(db, start, weeks, slots, editing=pid)
    with db.tx() as c:
        c.execute("DELETE FROM schedule_slots WHERE plan_id=?", (pid,))
        c.execute("UPDATE schedule_plans SET start_date=?, end_date=?, note=? WHERE id=?",
                  (d2s(start), d2s(end), note, pid))
        c.executemany("INSERT INTO schedule_slots(plan_id,weekday,start_min,end_min,label) VALUES(?,?,?,?,?)",
                      [(pid, wd, a, b, lbl) for wd, a, b, lbl in slots])
    _schedule_changed(db, start)


def delete_schedule(db: Database, pid: int) -> None:
    """Remove a queued schedule. The database refuses once the schedule has started."""
    with db.tx() as c:
        c.execute("DELETE FROM schedule_slots WHERE plan_id=?", (pid,))
        c.execute("DELETE FROM schedule_plans WHERE id=?", (pid,))


def _schedule_changed(db: Database, start: date) -> None:
    # today's plan may change if the schedule starts today and no work was logged yet
    if start == date.today():
        from .planner import replan_today
        replan_today(db)


# ---------------------------------------------------------------------------
# attendance (check-in / check-out)
# ---------------------------------------------------------------------------
def open_session(db: Database):
    return db.one("SELECT * FROM work_sessions WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1")


def check_in(db: Database) -> None:
    if open_session(db):
        return
    db.x("INSERT INTO work_sessions(day,started_at) VALUES(?,?)", (d2s(date.today()), now_s()))


def check_out(db: Database) -> Optional[int]:
    s = open_session(db)
    if not s:
        return None
    db.x("UPDATE work_sessions SET ended_at=? WHERE id=?", (now_s(), s["id"]))
    a = datetime.fromisoformat(s["started_at"])
    return int((datetime.now() - a).total_seconds() // 60)


def close_stale_sessions(db: Database) -> None:
    """A session left open on a previous day is closed at 23:59 of that day."""
    for s in db.q("SELECT * FROM work_sessions WHERE ended_at IS NULL AND day<?", (d2s(date.today()),)):
        db.x("UPDATE work_sessions SET ended_at=?, auto_closed=1 WHERE id=?", (s["day"] + " 23:59:00", s["id"]))


def sessions_of(db: Database, day: date):
    return db.q("SELECT * FROM work_sessions WHERE day=? ORDER BY started_at", (d2s(day),))


def delete_session(db: Database, sid: int) -> None:
    db.x("DELETE FROM work_sessions WHERE id=?", (sid,))


def _intervals(rows, day: date) -> list[tuple[int, int]]:
    out = []
    for s in rows:
        a = datetime.fromisoformat(s["started_at"])
        b = datetime.fromisoformat(s["ended_at"]) if s["ended_at"] else datetime.now()
        am = a.hour * 60 + a.minute
        bm = (b.hour * 60 + b.minute) if b.date() == day else 24 * 60
        if bm > am:
            out.append((am, bm))
    return out


def unlogged_minutes(db: Database, day: Optional[date] = None) -> int:
    """Checked-in time of the day that is not yet assigned to any task."""
    day = day or date.today()
    session = sum(b - a for a, b in _intervals(sessions_of(db, day), day))
    logged = db.scalar("SELECT SUM(minutes) FROM work_logs WHERE day=?", (d2s(day),), default=0)
    return max(0, session - logged)


# ---------------------------------------------------------------------------
# task work logs & completion
# ---------------------------------------------------------------------------
LOG_GRACE_HOUR = 12  # yesterday's work can still be logged until noon


def log_open_day(now: Optional[datetime] = None) -> date:
    """The earliest day whose work logs can still change (mirrors db.LOG_OPEN_DAY)."""
    now = now or datetime.now()
    return now.date() - timedelta(days=1) if now.hour < LOG_GRACE_HOUR else now.date()


def log_work(db: Database, task_id: int, minutes: int, day: Optional[date] = None, note: str = "") -> None:
    day = day or date.today()
    if day < log_open_day() or day > date.today():
        raise ValueError(_("Past days are locked."))
    if minutes > 0:
        db.x("INSERT INTO work_logs(task_id,day,minutes,note) VALUES(?,?,?,?)", (task_id, d2s(day), int(minutes), note))
        db.x("UPDATE tasks SET status='doing' WHERE id=? AND status='todo'", (task_id,))


def logs_of(db: Database, day: date):
    return db.q("SELECT l.*, t.title FROM work_logs l JOIN tasks t ON t.id=l.task_id WHERE l.day=? ORDER BY l.id",
                (d2s(day),))


def delete_log(db: Database, log_id: int) -> Optional[dict]:
    """Remove a log entry; returns the row so restore_log can undo it."""
    row = db.one("SELECT * FROM work_logs WHERE id=?", (log_id,))
    db.x("DELETE FROM work_logs WHERE id=?", (log_id,))
    return dict(row) if row else None


def restore_log(db: Database, row: Optional[dict]) -> None:
    if row:
        cols = list(row)
        db.x(f"INSERT OR IGNORE INTO work_logs({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
             [row[k] for k in cols])


class OrderError(ValueError):
    """A phase can't be finished before the phases before it."""


def finish_blocker(db: Database, task_id: int) -> Optional[Task]:
    t = Tree(db).get(task_id)
    return phase_blocker(t) if t and not t.done else None


def complete_task(db: Database, task_id: int) -> list[tuple[int, str]]:
    """Mark done (and auto-complete parents whose parts are all finished). Returns rewards [(credits, reason)].
    Raises OrderError when an earlier phase is still open."""
    tree = Tree(db)
    t = tree.get(task_id)
    if not t:
        return []
    blocker = phase_blocker(t)
    if blocker:
        raise OrderError(_('Finish “{0}” first: it is the phase before “{1}”.', blocker.title, t.title))
    earned: list[tuple[int, str]] = []
    with db.tx() as c:
        for x in t.walk():  # finishing a task finishes everything inside it
            if not x.done:
                c.execute("UPDATE tasks SET status='done', completed_at=? WHERE id=?", (now_s(), x.id))
    earned += _task_reward(db, Tree(db), task_id)
    earned += _settle(db, t.root.id)
    return earned


def _settle(db: Database, root_id: int) -> list[tuple[int, str]]:
    """Finish parents whose parts are all done, as soon as their phase order allows it
    (a phase whose parts were finished early completes when the phase before it is done)."""
    earned: list[tuple[int, str]] = []
    changed = True
    while changed:
        changed = False
        tree = Tree(db)
        root = tree.get(root_id)
        if not root:
            break
        for x in root.walk():
            if x.children and not x.done and all(c.done for c in x.children) and not phase_blocker(x):
                set_status_raw(db, x.id, "done")
                earned += _task_reward(db, Tree(db), x.id)
                changed = True
                break
    return earned


def open_today(db: Database, tree: Optional[Tree] = None) -> list[tuple[Task, int]]:
    """Tasks planned for today that are not done yet, with the minutes still planned."""
    today = date.today()
    plan = get_plan(db, today) or {}
    if not plan:
        return []
    tree = tree or Tree(db)
    worked = {r["task_id"]: r["m"] for r in
              db.q("SELECT task_id, SUM(minutes) m FROM work_logs WHERE day=? GROUP BY task_id", (d2s(today),))}
    out = []
    for tid, m in sorted(plan.items(), key=lambda x: -x[1]):
        t = tree.get(tid)
        w = worked.get(tid, 0)
        if t and not t.done and w < m * 0.9:
            out.append((t, max(5, m - w)))
    return out


def today_reminder(db: Database, exclude: Optional[int] = None) -> str:
    """Gentle one-line reminder of what is still open in today's plan ("" if nothing)."""
    items = [(t, left) for t, left in open_today(db) if t.id != exclude]
    if not items:
        return ""
    names = ", ".join(f"{t.title} ({fmt_min(left)})" for t, left in items[:3])
    more = _(' and {0} more', len(items) - 3) if len(items) > 3 else ""
    return _('Still planned for today: {0}{1}.', names, more)


def reopen_task(db: Database, task_id: int) -> int:
    """Undo "done". Reopens the task, its parents (they can't be done with open work inside) and the
    sub tasks that were ticked automatically with it (completed at the same time or later; sub tasks
    finished on their own before stay done). Their completion rewards are withdrawn.
    Returns the number of tasks reopened."""
    tree = Tree(db)
    t = tree.get(task_id)
    if not t:
        return 0
    targets = []
    if t.done:
        since = t.completed_at or ""
        targets += [x for x in t.walk() if x.done and (x.completed_at or "") >= since]
    p = t.parent
    while p:
        if p.done:
            targets.append(p)
        p = p.parent
    with db.tx() as c:
        for x in targets:
            c.execute("UPDATE tasks SET status='todo', completed_at=NULL WHERE id=?", (x.id,))
            c.execute("DELETE FROM reward_ledger WHERE key IN (?,?)", (f"task:{x.id}", f"goal:{x.id}"))
    return len(targets)


FAST_MIN_SHARE = 0.4  # "faster than estimated" needs at least 40% of the estimate really logged


def _task_reward(db: Database, tree: Tree, tid: int) -> list[tuple[int, str]]:
    t = tree.get(tid)
    if not t:
        return []
    today = date.today()
    due = t.eff_due
    ahead = (due - today).days if due else 0
    amount, why = 0, []
    if t.is_root:
        if due and ahead > 0:
            amount += min(480, 30 + 30 * ahead)
            why.append(E_('grand task finished {0}d early', ahead))
        elif due and ahead == 0:
            amount += 30
            why.append(E_("grand task finished on time"))
        key = f"goal:{t.id}"
    else:
        if not t.is_leaf:
            return []
        if due and ahead > 0:
            amount += min(120, 10 * ahead + t.est_minutes // 12)
            why.append(E_('{0}d before deadline', ahead))
        elif due and ahead == 0:
            amount += 5
            why.append(E_("on time"))
        # faster than estimated -- only for real work: logging 1 minute and ticking "done" earns nothing
        if FAST_MIN_SHARE * t.est_minutes <= t.own_logged < t.est_minutes * 0.85:
            saved = t.est_minutes - t.own_logged
            amount += min(60, saved // 4)
            why.append(E_('{0} faster than estimated', fmt_min(saved)))
        key = f"task:{t.id}"
    if amount <= 0:
        return []
    reason = E_("“{0}” — {1}", t.title, ", ".join(why))
    try:
        db.x("INSERT INTO reward_ledger(day,amount,reason,key) VALUES(?,?,?,?)", (d2s(today), amount, reason, key))
    except sqlite3.IntegrityError:  # already rewarded (the key is unique)
        return []
    return [(amount, reason)]


# ---------------------------------------------------------------------------
# daily report
# ---------------------------------------------------------------------------
OTHER_WORK_CREDIT = 0.5  # time spent on unplanned tasks instead of today's plan counts half


def build_report(db: Database, day: date, tree: Optional[Tree] = None, capacity: Optional[Capacity] = None) -> dict:
    tree = tree or Tree(db, include_deleted=True)
    capacity = capacity or Capacity(db)
    plan = get_plan(db, day)
    if plan is None:
        # Only today's plan is made on demand. A past day that never had a plan is not given one
        # after the fact (it would be built from today's tasks): it is scored on attendance only.
        plan = ensure_plan(db, day, Tree(db), capacity) if day == date.today() else {}
    worked: dict[int, int] = {}
    for r in db.q("SELECT task_id, SUM(minutes) m FROM work_logs WHERE day=? GROUP BY task_id", (d2s(day),)):
        worked[r["task_id"]] = r["m"]

    items = []
    for tid in sorted(set(plan) | set(worked), key=lambda i: (i not in plan, -plan.get(i, 0))):
        t = tree.get(tid)
        p, w = plan.get(tid, 0), worked.get(tid, 0)
        finished_today = bool(t and t.completed_day == day)
        if p == 0:
            st = "bonus"
        elif w >= p * 0.9 or finished_today:
            st = "done"
        elif w > 0:
            st = "partial"
        else:
            st = "missed"
        items.append({
            "task_id": tid, "title": t.title if t else _('Task #{0}', tid),
            "path": " › ".join(t.path) if t else "", "color": t.color if t else 0,
            "planned": p, "worked": w, "status": st, "finished": finished_today,
        })

    planned_total = sum(plan.values())
    worked_total = sum(worked.values())
    finished_ids = {i["task_id"] for i in items if i["finished"]}
    adherence = None
    other_minutes = sum(w for t, w in worked.items() if t not in plan)
    other_credit = 0
    if planned_total:
        # finishing a task counts as doing its whole share, even if it took less time
        credit = sum(plan[t] if t in finished_ids else min(plan[t], worked.get(t, 0)) for t in plan)
        # work on other tasks instead of the plan still counts, at half value (gentle penalty)
        other_credit = int(min(other_minutes, planned_total - credit) * OTHER_WORK_CREDIT)
        adherence = min(1.0, (credit + other_credit) / planned_total)

    # attendance vs locked schedule
    slots: list[Slot] = capacity.slots(day)
    sessions = sessions_of(db, day)
    iv = _intervals(sessions, day)
    sched_total = sum(s.minutes for s in slots)
    slot_rows = []
    in_slot = 0
    on_time = 0
    for s in slots:
        ov = sum(max(0, min(b, s.end) - max(a, s.start)) for a, b in iv)
        starts = [a for a, b in iv if b > s.start and a < s.end]
        first = min(starts) if starts else None
        ok = first is not None and first <= s.start + PUNCTUALITY_GRACE
        in_slot += ov
        on_time += 1 if ok else 0
        slot_rows.append({"start": s.start, "end": s.end, "label": s.label, "attended": ov,
                          "first_start": first, "on_time": ok})
    attendance = min(1.0, in_slot / sched_total) if sched_total else None
    punctuality = (on_time / len(slots)) if slots else None
    session_total = sum(b - a for a, b in iv)

    parts = [(adherence, 0.6), (attendance, 0.25), (punctuality, 0.15)]
    parts = [(v, w) for v, w in parts if v is not None]
    if parts:
        score = round(100 * sum(v * w for v, w in parts) / sum(w for _v, w in parts))
    else:
        score = 100 if worked_total > 0 else None
    if score is not None and not planned_total:
        # nothing was planned: being there is good, but it is not a perfect day
        score = min(score, ATTENDANCE_ONLY_CAP)
    exception = capacity.exceptions.get(day)
    if exception:
        score = None  # sick day, holiday...: not scored, streak not broken

    completed = [t for t in tree.by_id.values() if t.completed_day == day and not t.deleted]
    comp_rows = []
    for t in completed:
        due = t.eff_due
        comp_rows.append({"title": t.title, "due": d2s(due) if due else None,
                          "ahead": (due - day).days if due else None, "root": t.is_root})

    rewards = [dict(r) for r in db.q("SELECT amount, reason FROM reward_ledger WHERE day=? ORDER BY id", (d2s(day),))]
    return {
        "day": d2s(day), "score": score, "planned": planned_total, "worked": worked_total,
        "adherence": adherence, "attendance": attendance, "punctuality": punctuality,
        "scheduled": sched_total, "session_minutes": session_total, "items": items,
        "slots": slot_rows, "sessions": [list(x) for x in iv], "completed": comp_rows,
        "rewards": rewards,
        "verdict": (_exception_verdict(exception, worked_total) if exception
                    else verdict(score, planned_total, worked_total)),
        "exception": exception,
        "other_minutes": other_minutes, "other_credit": other_credit,
    }


def verdict_text(rep: dict) -> str:
    """The report's verdict in the current language (computed again from its numbers)."""
    if rep.get("exception"):
        return _exception_verdict(rep["exception"], rep.get("worked") or 0)
    if "planned" in rep:
        return verdict(rep.get("score"), rep.get("planned") or 0, rep.get("worked") or 0)
    return stored(rep.get("verdict", ""))


def _exception_verdict(kind: str, worked: int) -> str:
    from .coach import EXCEPTION_KINDS
    label = EXCEPTION_KINDS.get(kind, EXCEPTION_KINDS["other"])[0]
    return _('{0} — not scored.', _(label)) + (_(" You still did some work, nice.") if worked else _(" Rest well."))


def verdict(score: Optional[int], planned: int, worked: int) -> str:
    if score is None:
        return _("Rest day — nothing was planned.")
    if planned == 0 and worked > 0:
        return _("Bonus work on a free day. Nice!")
    if planned == 0:
        return _("Attendance only — you showed up, but nothing was planned.")
    if score >= 95:
        return _("Perfect execution. You did exactly what the day needed.")
    if score >= 85:
        return _("Excellent day — right on schedule.")
    if score >= 70:
        return _("Good day, a few things slipped. Catch up tomorrow.")
    if score >= 50:
        return _("Half of the plan got done. The schedule will rebalance.")
    if score > 0:
        return _("Tough day. Tomorrow's plan absorbs the backlog — start early.")
    return _("Nothing done on a planned day.")


def get_report(db: Database, day: date) -> dict:
    r = db.one("SELECT data FROM daily_reports WHERE day=?", (d2s(day),))
    if r:
        return json.loads(r["data"])
    return build_report(db, day)


def finalize_days(db: Database) -> list[str]:
    """Freeze reports of every past day not yet finalized and award day rewards.

    Yesterday is frozen at noon, once its logs are locked."""
    close_stale_sessions(db)
    today = log_open_day()
    last = db.scalar("SELECT MAX(day) FROM daily_reports")
    first_activity = db.scalar(
        "SELECT MIN(d) FROM (SELECT MIN(day) d FROM work_logs UNION SELECT MIN(day) FROM daily_plan_meta "
        "UNION SELECT MIN(day) FROM work_sessions UNION SELECT MIN(start_date) FROM schedule_plans)")
    if not first_activity:
        return []
    start = s2d(last) + timedelta(days=1) if last else s2d(first_activity)
    start = max(start, today - timedelta(days=60))
    done = []
    tree = Tree(db, include_deleted=True)
    cap = Capacity(db)
    d = start
    while d < today:
        rep = build_report(db, d, tree, cap)
        if rep["planned"] or rep["worked"] or rep["scheduled"] or rep.get("exception"):
            db.x("INSERT OR REPLACE INTO daily_reports(day,score,planned,worked,data,finalized_at) VALUES(?,?,?,?,?,?)",
                 (d2s(d), rep["score"] if rep["score"] is not None else -1, rep["planned"], rep["worked"],
                  json.dumps(rep), now_s()))
            _day_rewards(db, d, rep)
            rep["rewards"] = [dict(r) for r in db.q("SELECT amount, reason FROM reward_ledger WHERE day=? ORDER BY id",
                                                    (d2s(d),))]
            db.x("UPDATE daily_reports SET data=? WHERE day=?", (json.dumps(rep), d2s(d)))
            done.append(d2s(d))
        d += timedelta(days=1)
    return done


def _award(db: Database, day: date, amount: int, reason: str, key: str) -> None:
    if amount <= 0:
        return
    db.x("INSERT OR IGNORE INTO reward_ledger(day,amount,reason,key) VALUES(?,?,?,?)",
         (d2s(day), amount, reason, key))


def _day_rewards(db: Database, day: date, rep: dict) -> None:
    s = rep["score"]
    if s is None:
        return
    if rep["planned"]:
        if s >= 90:
            _award(db, day, 30, E_("Outstanding day ({0}/100)", s), f"day:{day}:score")
        elif s >= 75:
            _award(db, day, 15, E_("Solid day ({0}/100)", s), f"day:{day}:score")
        extra = rep["worked"] - rep["planned"]
        if extra >= 20 and (rep["adherence"] or 0) >= 0.9:
            _award(db, day, min(60, extra // 2), E_("Extra effort: {0} beyond the plan", fmt_min(extra)), f"day:{day}:extra")
    st = streak(db, day)
    bonus = {3: 30, 7: 90, 14: 180, 30: 400}.get(st)
    if bonus:
        _award(db, day, bonus, E_("{0}-day streak 🔥", st), f"day:{day}:streak")


def streak(db: Database, upto: date, threshold: int = 75) -> int:
    """Consecutive finalized days with score >= threshold (rest days are skipped)."""
    n = 0
    for r in db.q("SELECT score FROM daily_reports WHERE day<=? ORDER BY day DESC LIMIT 400", (d2s(upto),)):
        if r["score"] == -1:
            continue
        if r["score"] < threshold:
            break
        n += 1
    return n


# ---------------------------------------------------------------------------
# rewards wallet
# ---------------------------------------------------------------------------
def balance(db: Database) -> int:
    return int(db.scalar("SELECT SUM(amount) FROM reward_ledger", (), 0))


def earned_total(db: Database) -> int:
    return int(db.scalar("SELECT SUM(amount) FROM reward_ledger WHERE amount>0", (), 0))


def ledger(db: Database, limit: int = 50):
    return db.q("SELECT * FROM reward_ledger ORDER BY id DESC LIMIT ?", (limit,))


def catalog(db: Database):
    return db.q("SELECT * FROM reward_catalog WHERE active=1 ORDER BY cost")


def add_reward(db: Database, title: str, cost: int, icon: str) -> None:
    db.x("INSERT INTO reward_catalog(title,icon,cost) VALUES(?,?,?)", (title, icon, cost))


def remove_reward(db: Database, rid: int) -> None:
    db.x("UPDATE reward_catalog SET active=0 WHERE id=?", (rid,))


def restore_reward(db: Database, rid: int) -> None:
    db.x("UPDATE reward_catalog SET active=1 WHERE id=?", (rid,))


def redeem(db: Database, rid: int) -> bool:
    r = db.one("SELECT * FROM reward_catalog WHERE id=?", (rid,))
    if not r or balance(db) < r["cost"]:
        return False
    db.x("INSERT INTO reward_ledger(day,amount,reason) VALUES(?,?,?)",
         (d2s(date.today()), -r["cost"], E_("Redeemed: {0}", r['title'])))
    return True
