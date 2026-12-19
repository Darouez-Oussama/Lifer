"""Smart scheduling.

* Capacity per day comes from the locked weekly work schedule.
* Every day, the available minutes are distributed over the open leaf tasks:
  1. each task first gets its *required pace*  = remaining / working days left
     (earliest deadline first; overdue tasks claim everything they need),
  2. leftover time is used to work ahead on the most urgent tasks
     (that is how you finish early and earn rewards).
* The same allocator, run day after day, gives a projection of when every
  task will be finished -> on track / at risk, calendar preview, suggested deadlines.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

from .db import Database, d2s, now_s, s2d
from .tasks import Task, Tree

MIN_CHUNK = 15  # never schedule less than this on a task (unless less remains)
FAR = date(2100, 1, 1)


# ---------------------------------------------------------------------------
# capacity from locked schedules
# ---------------------------------------------------------------------------
@dataclass
class Slot:
    start: int  # minutes from midnight
    end: int
    label: str = ""

    @property
    def minutes(self) -> int:
        return max(0, self.end - self.start)


class Capacity:
    def __init__(self, db: Database):
        self.default = int(db.get_setting("default_capacity") or 240)
        self.plans = []
        for p in db.q("SELECT * FROM schedule_plans ORDER BY start_date"):
            slots: dict[int, list[Slot]] = {}
            for s in db.q("SELECT * FROM schedule_slots WHERE plan_id=? ORDER BY start_min", (p["id"],)):
                slots.setdefault(s["weekday"], []).append(Slot(s["start_min"], s["end_min"], s["label"]))
            self.plans.append((s2d(p["start_date"]), s2d(p["end_date"]), slots, p["id"]))
        # exception days (sick, holiday...): no work planned, not scored
        self.exceptions: dict[date, str] = {s2d(r["day"]): r["kind"]
                                            for r in db.q("SELECT day, kind FROM exception_days")}
        self._cache: dict[date, int] = {}
        self._cum: dict[date, int] = {}

    def plan_for(self, d: date):
        for a, b, slots, pid in self.plans:
            if a <= d <= b:
                return a, b, slots, pid
        return None

    def slots(self, d: date) -> list[Slot]:
        if d in self.exceptions:
            return []
        p = self.plan_for(d)
        return list(p[2].get(d.weekday(), [])) if p else []

    def has_plan(self, d: date) -> bool:
        return self.plan_for(d) is not None

    def cap(self, d: date) -> int:
        if d not in self._cache:
            p = self.plan_for(d)
            if d in self.exceptions:
                self._cache[d] = 0
            else:
                self._cache[d] = sum(s.minutes for s in p[2].get(d.weekday(), [])) if p else self.default
        return self._cache[d]

    def workdays(self, a: date, b: date) -> int:
        """Number of days in [a, b] with capacity > 0."""
        if b < a:
            return 0
        if (b - a).days > 400:
            b = a + timedelta(days=400)
        n, d = 0, a
        while d <= b:
            if self.cap(d) > 0:
                n += 1
            d += timedelta(days=1)
        return n


# ---------------------------------------------------------------------------
# the allocator
# ---------------------------------------------------------------------------
@dataclass
class Cand:
    id: int
    remaining: int
    start: date
    due: date
    priority: int
    order: tuple


def _wd_cached(capacity: Capacity):
    memo: dict[tuple[date, date], int] = {}

    def wd(a: date, b: date) -> int:
        k = (a, b)
        if k not in memo:
            memo[k] = capacity.workdays(a, b)
        return memo[k]
    return wd


def allocate(day: date, cands: list[Cand], cap: int, workdays) -> dict[int, int]:
    alloc: dict[int, int] = {}
    if cap <= 0:
        return alloc
    active = [c for c in cands if c.remaining > 0 and c.start <= day]
    active.sort(key=lambda c: (c.due, c.priority, c.order))
    left = cap
    # pass 1 - required pace
    for c in active:
        if left <= 0:
            break
        days = workdays(day, c.due) if c.due >= day else 1
        need = c.remaining / max(1, days)
        need = min(c.remaining, int(math.ceil(need / 5.0) * 5))
        if need < MIN_CHUNK:
            need = min(c.remaining, MIN_CHUNK)
        a = min(need, left)
        if a > 0:
            alloc[c.id] = a
            left -= a
    # pass 2 - work ahead (cap one task at 60% of the day first, then free)
    for limit in (int(cap * 0.6), cap):
        for c in active:
            if left < 5:
                break
            have = alloc.get(c.id, 0)
            extra = min(c.remaining - have, left, max(0, limit - have))
            if extra >= 5:
                alloc[c.id] = have + extra
                left -= extra
    return {k: v for k, v in alloc.items() if v > 0}


def _cands(tree: Tree, remaining: dict[int, int], ref: date) -> list[Cand]:
    out = []
    for t in tree.leaves():
        if t.id not in remaining:
            continue
        out.append(Cand(id=t.id, remaining=remaining[t.id], start=t.eff_start or ref, due=t.eff_due or FAR,
                        priority=t.priority, order=(t.root.position, t.root.id, t.depth, t.position, t.id)))
    return out


def _logs_before(db: Database, day: date) -> dict[int, int]:
    return {r["task_id"]: r["m"] for r in
            db.q("SELECT task_id, SUM(minutes) m FROM work_logs WHERE day<? GROUP BY task_id", (d2s(day),))}


def _remaining_at_start_of(tree: Tree, db: Database, day: date) -> dict[int, int]:
    before = _logs_before(db, day)
    rem = {}
    for t in tree.leaves():
        created = s2d(t.created_at)
        if created and created > day:
            continue
        if t.done and t.completed_day and t.completed_day < day:
            continue
        left = t.est_minutes - before.get(t.id, 0)
        rem[t.id] = left if left > 0 else 30  # under-estimated: keep a small chunk
    return rem


# ---------------------------------------------------------------------------
# frozen plan of the day
# ---------------------------------------------------------------------------
def get_plan(db: Database, day: date) -> Optional[dict[int, int]]:
    if not db.one("SELECT 1 FROM daily_plan_meta WHERE day=?", (d2s(day),)):
        return None
    return {r["task_id"]: r["minutes"] for r in db.q("SELECT * FROM daily_plans WHERE day=?", (d2s(day),))}


def compute_plan(db: Database, day: date, tree: Optional[Tree] = None,
                 capacity: Optional[Capacity] = None, cap: Optional[int] = None) -> tuple[dict[int, int], int]:
    tree = tree or Tree(db)
    capacity = capacity or Capacity(db)
    rem = _remaining_at_start_of(tree, db, day)
    if cap is None:
        cap = capacity.cap(day)
    return allocate(day, _cands(tree, rem, day), cap, _wd_cached(capacity)), cap


def ensure_plan(db: Database, day: date, tree: Optional[Tree] = None,
                capacity: Optional[Capacity] = None, store: bool = True) -> dict[int, int]:
    """Plan of a day; generated once and frozen (future days are only previewed).
    store=False only reads: a missing plan is computed but not saved (the background reminder helper
    must not freeze a plan of its own, which another device's plan would then have to replace)."""
    existing = get_plan(db, day)
    if existing is not None:
        return existing
    plan, cap = compute_plan(db, day, tree, capacity)
    if store and day <= date.today():
        _store(db, day, plan, cap)
    return plan


def _store(db: Database, day: date, plan: dict[int, int], cap: int) -> None:
    ds = d2s(day)
    with db.tx() as c:
        c.execute("DELETE FROM daily_plans WHERE day=?", (ds,))
        c.execute("INSERT OR REPLACE INTO daily_plan_meta(day,capacity,generated_at) VALUES(?,?,?)",
                  (ds, cap, now_s()))
        c.executemany("INSERT INTO daily_plans(day,task_id,minutes) VALUES(?,?,?)",
                      [(ds, k, v) for k, v in plan.items()])


def remaining_capacity_today(db: Database, capacity: Capacity) -> int:
    """Session time still ahead today + work already logged today (a re-plan must stay achievable)."""
    d = date.today()
    logged = int(db.scalar("SELECT SUM(minutes) FROM work_logs WHERE day=?", (d2s(d),), 0))
    if not capacity.has_plan(d):
        return capacity.cap(d)
    now = minutes_of(datetime.now())
    ahead = sum(max(0, s.end - max(s.start, now)) for s in capacity.slots(d))
    return min(capacity.cap(d), ahead + logged)


def replan_today(db: Database) -> dict[int, int]:
    d = date.today()
    if db.one("SELECT 1 FROM daily_reports WHERE day=?", (d2s(d),)):
        return get_plan(db, d) or {}
    capacity = Capacity(db)
    plan, cap = compute_plan(db, d, capacity=capacity, cap=remaining_capacity_today(db, capacity))
    _store(db, d, plan, cap)
    return plan


# ---------------------------------------------------------------------------
# projection into the future
# ---------------------------------------------------------------------------
@dataclass
class Projection:
    daily: dict[date, dict[int, int]] = field(default_factory=dict)
    finish: dict[int, date] = field(default_factory=dict)
    unfinished: set[int] = field(default_factory=set)
    capacity: Optional[Capacity] = None

    def finish_of(self, t: Task) -> Optional[date]:
        """Projected finish date of any task (parents = last leaf)."""
        if t.done:
            return t.completed_day
        if t.is_leaf:
            if t.id in self.unfinished:
                return None
            return self.finish.get(t.id)
        ds = []
        for c in t.children:
            f = self.finish_of(c)
            if f is None and not c.done:
                return None
            if f:
                ds.append(f)
        return max(ds) if ds else None

    def health(self, t: Task) -> tuple[str, int]:
        """(state, slack_days). state: done | overdue | at_risk | on_track | idle"""
        today = date.today()
        if t.done:
            due = t.eff_due
            cd = t.completed_day
            return "done", ((due - cd).days if due and cd else 0)
        due = t.eff_due
        f = self.finish_of(t)
        if due and due < today:
            return "overdue", (due - today).days
        if f is None:
            return "at_risk", -999
        if not due:
            return "on_track", 0
        slack = (due - f).days
        return ("on_track" if slack >= 0 else "at_risk"), slack

    def load(self, d: date) -> int:
        return sum(self.daily.get(d, {}).values())


def project(db: Database, tree: Optional[Tree] = None, horizon: int = 180,
            extra: Optional[Cand] = None, store: bool = True) -> Projection:
    tree = tree or Tree(db)
    capacity = Capacity(db)
    wd = _wd_cached(capacity)
    today = date.today()

    logged_all = {t.id: t.own_logged for t in tree.leaves()}
    logged_today = {r["task_id"]: r["m"] for r in
                    db.q("SELECT task_id, SUM(minutes) m FROM work_logs WHERE day=? GROUP BY task_id",
                         (d2s(today),))}
    rem: dict[int, int] = {}
    for t in tree.leaves():
        if t.done:
            continue
        left = t.est_minutes - logged_all.get(t.id, 0)
        rem[t.id] = left if left > 0 else 30

    proj = Projection(capacity=capacity)
    plan_today = ensure_plan(db, today, tree, capacity, store=store)
    today_alloc = {}
    for tid, m in plan_today.items():
        if tid in rem:
            todo = max(0, m - logged_today.get(tid, 0))
            todo = min(todo, rem[tid])
            if todo:
                today_alloc[tid] = todo
                rem[tid] -= todo
    proj.daily[today] = {tid: m for tid, m in plan_today.items()}
    for tid in list(rem):
        if rem[tid] <= 0:
            proj.finish[tid] = today
            del rem[tid]

    cands = _cands(tree, rem, today)
    if extra:
        cands.append(extra)
        rem[extra.id] = extra.remaining
    by_id = {c.id: c for c in cands}
    d = today
    for _i in range(horizon):
        if not rem:
            break
        d += timedelta(days=1)
        alloc = allocate(d, [by_id[i] for i in rem], capacity.cap(d), wd)
        if alloc:
            proj.daily[d] = alloc
        for tid, m in alloc.items():
            by_id[tid].remaining -= m
            rem[tid] -= m
            if rem[tid] <= 0:
                proj.finish[tid] = d
                del rem[tid]
    proj.unfinished = set(rem)
    return proj


def suggest_due(db: Database, start: date, est_minutes: int) -> date:
    """Earliest realistic deadline for a new grand task given the current workload (+15% buffer)."""
    extra = Cand(id=-1, remaining=max(15, est_minutes), start=max(start, date.today()),
                 due=FAR - timedelta(days=1), priority=3, order=(10 ** 9,))
    p = project(db, horizon=365, extra=extra)
    f = p.finish.get(-1)
    if not f:
        f = date.today() + timedelta(days=365)
    span = max(1, (f - start).days)
    return f + timedelta(days=max(1, int(math.ceil(span * 0.15))))


def required_daily(t: Task, capacity: Capacity) -> Optional[int]:
    """Minutes per working day needed to finish `t` on time."""
    due = t.eff_due
    if not due or t.done:
        return None
    left = t.remaining
    days = capacity.workdays(max(date.today(), t.eff_start or date.today()), due)
    return int(math.ceil(left / days)) if days else left


def fmt_min(m: int | float | None) -> str:
    if m is None:
        return "—"
    from .i18n import is_rtl, units
    hu, mu = units()
    m = int(round(m))
    if m < 60:
        return f"{m}{mu}"
    h, mm = divmod(m, 60)
    if not mm:
        return f"{h}{hu}"
    # "1h05" reads wrongly in right-to-left text, so Arabic spells out both units: "1س 5د"
    return f"{h}{hu} {mm}{mu}" if is_rtl() else f"{h}{hu}{mm:02d}"


def time_of(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def minutes_of(dt: datetime) -> int:
    return dt.hour * 60 + dt.minute
