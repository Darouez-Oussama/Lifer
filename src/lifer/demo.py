"""Realistic sample data (3 weeks of history) — used by `python src/main.py --demo`.

Writes into its own database (data/demo/), never into your real one.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from . import planner, tracking
from .db import Database, d2s
from .tasks import Tree, create_task, set_status_raw


def seed_accounts(book) -> None:
    """The demo data folder: a personal account and a sample business."""
    from .business import demo
    if not any(a.business for a in book.accounts):
        book.create("business", "Lumen Workshop", 2)
    for acc, fill in ((book.accounts[0], seed), (next(a for a in book.accounts if a.business), demo.seed)):
        db = book.open(acc.id)
        try:
            fill(db)
        finally:
            db.close()


def seed(db: Database) -> None:
    if db.one("SELECT 1 FROM tasks LIMIT 1"):
        return
    rnd = random.Random(7)
    T = date.today()
    start = T - timedelta(days=T.weekday()) - timedelta(days=14)  # Monday, two weeks ago
    db.set_setting("user_name", "Alex")
    db.set_setting("onboarded", "1")

    # locked schedule: 4 weeks from two Mondays ago (inserted directly: history)
    pid = db.x("INSERT INTO schedule_plans(start_date,end_date,note) VALUES(?,?,?)",
               (d2s(start), d2s(start + timedelta(days=27)), "Thesis sprint"))
    slots = []
    for wd in range(5):
        slots += [(pid, wd, 9 * 60, 12 * 60, "Deep work"), (pid, wd, 14 * 60, 16 * 60 + 30, "Afternoon")]
    slots.append((pid, 5, 10 * 60, 12 * 60, "Weekend"))
    db.many("INSERT INTO schedule_slots(plan_id,weekday,start_min,end_min,label) VALUES(?,?,?,?,?)", slots)

    def goal(title, s, e, color, mode="seq", prio=1, desc=""):
        return create_task(db, title, start=s, due=e, color=color, mode=mode, priority=prio, description=desc)

    th = goal("Master's thesis", start, T + timedelta(days=24), 0, desc="Final thesis on energy-efficient ML.")
    lit = create_task(db, "Literature review", th, est_minutes=600)
    create_task(db, "Collect & filter papers", lit, est_minutes=180)
    create_task(db, "Read and annotate", lit, est_minutes=300)
    create_task(db, "Write synthesis", lit, est_minutes=180)
    create_task(db, "Methodology", th, est_minutes=480, priority=1)
    exp = create_task(db, "Experiments", th, est_minutes=720)
    create_task(db, "Set up pipeline", exp, est_minutes=240)
    create_task(db, "Run benchmarks", exp, est_minutes=300)
    create_task(db, "Analyse results", exp, est_minutes=180)
    create_task(db, "Write chapters", th, est_minutes=600)

    fl = goal("Learn Flutter & ship an app", start + timedelta(days=3), T + timedelta(days=10), 1, mode="par", prio=2)
    for t, m in [("Dart basics", 240), ("Widgets & layout", 360), ("State management", 300),
                 ("Build portfolio app", 480)]:
        create_task(db, t, fl, est_minutes=m)

    dl = goal("Driving licence theory", T - timedelta(days=4), T + timedelta(days=8), 2, prio=2)
    for t, m in [("Road signs", 180), ("Priority rules", 150), ("Practice tests", 240)]:
        create_task(db, t, dl, est_minutes=m)

    goal("Portfolio website", T + timedelta(days=6), T + timedelta(days=30), 6, prio=3)
    pw = db.scalar("SELECT id FROM tasks WHERE title='Portfolio website'")
    for t, m in [("Design in Figma", 240), ("Build pages", 420), ("Deploy", 60)]:
        create_task(db, t, pw, est_minutes=m)

    db.x("UPDATE tasks SET created_at=?", (d2s(start - timedelta(days=1)) + " 10:00:00",))
    db.x("UPDATE tasks SET created_at=? WHERE id IN (SELECT id FROM tasks WHERE title IN "
         "('Driving licence theory','Road signs','Priority rules','Practice tests'))",
         (d2s(T - timedelta(days=5)) + " 10:00:00",))

    # simulate the past days
    cap = planner.Capacity(db)
    d = start
    while d < T:
        tree = Tree(db)
        plan = planner.ensure_plan(db, d, tree, cap)
        mood = rnd.choice([0.55, 0.8, 0.95, 1.0, 1.0, 1.1, 1.2])
        for s in cap.slots(d):
            if rnd.random() < 0.08 and mood < 0.9:
                continue
            late = rnd.choice([0, 0, 2, 5, 8, 15, 25]) if mood < 1.05 else rnd.choice([0, 0, 3])
            a = s.start + late
            b = s.end - rnd.choice([0, 0, 10, 20]) if mood < 1 else s.end + rnd.choice([0, 10, 25])
            db.x("INSERT INTO work_sessions(day,started_at,ended_at) VALUES(?,?,?)",
                 (d2s(d), f"{d2s(d)} {a // 60:02d}:{a % 60:02d}:00", f"{d2s(d)} {b // 60:02d}:{b % 60:02d}:00"))
        for tid, m in plan.items():
            w = int(m * mood * rnd.uniform(0.75, 1.1) / 5) * 5
            if rnd.random() < 0.1:
                w = 0
            if w > 0:
                db.x("INSERT INTO work_logs(task_id,day,minutes,created_at) VALUES(?,?,?,?)",
                     (tid, d2s(d), w, f"{d2s(d)} 17:00:00"))
        tree = Tree(db)
        for t in tree.leaves():
            if not t.done and t.own_logged >= t.est_minutes * rnd.uniform(0.8, 1.0):
                set_status_raw(db, t.id, "done")
                db.x("UPDATE tasks SET completed_at=? WHERE id=?", (f"{d2s(d)} 17:30:00", t.id))
                due = t.eff_due
                ahead = (due - d).days if due else 0
                if ahead > 0:
                    amount = min(120, 10 * ahead + t.est_minutes // 12)
                    db.x("INSERT OR IGNORE INTO reward_ledger(day,amount,reason,key) VALUES(?,?,?,?)",
                         (d2s(d), amount, f"“{t.title}” — {ahead}d before deadline", f"task:{t.id}"))
        # parents whose children are all done
        for _i in range(3):
            tree = Tree(db)
            for t in tree.by_id.values():
                if t.children and not t.done and all(c.done for c in t.children):
                    set_status_raw(db, t.id, "done")
                    db.x("UPDATE tasks SET completed_at=? WHERE id=?", (f"{d2s(d)} 17:45:00", t.id))
        d += timedelta(days=1)

    # two habits with some history, and two ideas waiting in the inbox
    from . import habits, notes
    for title, per_week, icon, color, rate in (("Read 20 pages", 5, "MENU_BOOK_ROUNDED", 1, 0.75),
                                               ("Workout", 3, "FITNESS_CENTER_ROUNDED", 2, 0.5)):
        hid = habits.create_habit(db, title, per_week, icon, color)
        for i in range(1, 21):
            if rnd.random() < rate:
                db.x("INSERT OR IGNORE INTO habit_checks(habit_id, day) VALUES(?,?)", (hid, d2s(T - timedelta(days=i))))
    notes.capture(db, "Ask supervisor about the survey sample size")
    notes.capture(db, "Idea: compare results with last year's thesis")

    tracking.finalize_days(db)
    # one redeemed reward
    r = db.one("SELECT id FROM reward_catalog WHERE title LIKE 'One series%'")
    if r and tracking.balance(db) >= 45:
        tracking.redeem(db, r["id"])
    # today: a session already running and some work logged
    now = datetime.now()
    planner.ensure_plan(db, T)
    if now.hour >= 10:
        db.x("INSERT INTO work_sessions(day,started_at,ended_at) VALUES(?,?,?)",
             (d2s(T), f"{d2s(T)} 09:04:00", f"{d2s(T)} {min(now.hour, 12):02d}:00:00"))
        plan = planner.get_plan(db, T) or {}
        if plan:
            tid, m = max(plan.items(), key=lambda x: x[1])
            tracking.log_work(db, tid, min(m, 90))
