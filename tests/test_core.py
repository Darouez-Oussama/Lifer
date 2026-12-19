"""Core logic tests:  .venv/bin/python -m pytest tests -q"""
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from momentum.db import Database  # noqa: E402
from momentum import planner, tasks, tracking, stats  # noqa: E402

T = date.today()


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "t.db")


def test_auto_deadlines_sequential(db):
    g = tasks.create_task(db, "Thesis", start=T, due=T + timedelta(days=9))
    a = tasks.create_task(db, "Research", g, est_minutes=600)
    b = tasks.create_task(db, "Writing", g, est_minutes=600)
    tr = tasks.Tree(db)
    ta, tb = tr.get(a), tr.get(b)
    assert ta.start == T and tb.due == T + timedelta(days=9)
    assert ta.due < tb.start
    # sub-sub tasks inherit the sub task window
    c = tasks.create_task(db, "Read papers", a, est_minutes=300)
    d = tasks.create_task(db, "Notes", a, est_minutes=300)
    tr = tasks.Tree(db)
    assert tr.get(c).start == ta.start and tr.get(d).due == ta.due
    assert tr.get(g).total_est == 1200


def test_parallel_and_manual(db):
    g = tasks.create_task(db, "Gym", start=T, due=T + timedelta(days=6), mode="par")
    a = tasks.create_task(db, "A", g, est_minutes=60)
    b = tasks.create_task(db, "B", g, est_minutes=60, manual=True, start=T + timedelta(days=2),
                          due=T + timedelta(days=30))
    tr = tasks.Tree(db)
    assert tr.get(a).start == T and tr.get(a).due == T + timedelta(days=6)
    assert tr.get(b).due == T + timedelta(days=6)  # clamped into parent window


def test_plan_prioritises_short_deadline(db):
    db.set_setting("default_capacity", 120)
    one = tasks.create_task(db, "One week", start=T, due=T + timedelta(days=6))
    two = tasks.create_task(db, "Two weeks", start=T, due=T + timedelta(days=13))
    tasks.update_task(db, one, est_minutes=7 * 60)
    tasks.update_task(db, two, est_minutes=7 * 60)
    plan = planner.ensure_plan(db, T)
    assert sum(plan.values()) == 120
    assert plan[one] >= 60 and plan[one] > plan.get(two, 0)
    proj = planner.project(db)
    tr = tasks.Tree(db)
    assert proj.health(tr.get(one))[0] == "on_track"
    assert proj.finish[one] <= T + timedelta(days=6)


def test_locked_schedule(db):
    start = tracking.next_plan_start(db)
    pid = tracking.create_schedule(db, start, 1, [(start.weekday(), 9 * 60, 11 * 60, "Morning")])
    with pytest.raises(Exception):
        db.x("UPDATE schedule_slots SET end_min=999 WHERE plan_id=?", (pid,))
    with pytest.raises(Exception):
        db.x("DELETE FROM schedule_plans WHERE id=?", (pid,))
    with pytest.raises(ValueError):
        tracking.create_schedule(db, start, 1, [])  # overlaps existing period
    assert tracking.next_plan_start(db) == start + timedelta(days=7)
    cap = planner.Capacity(db)
    assert cap.cap(start) == 120
    assert cap.cap(start + timedelta(days=1)) == 0


def test_queued_schedule_is_editable_until_it_starts(db):
    cur = tracking.create_schedule(db, T, 1, [(T.weekday(), 9 * 60, 11 * 60, "Now")])
    start = tracking.next_plan_start(db)  # the day after the current one ends
    pid = tracking.create_schedule(db, start, 2, [(0, 9 * 60, 10 * 60, "Typo")])
    # fix the typo: different hours, one week, starting a week later
    tracking.update_schedule(db, pid, start + timedelta(days=7), 1, [(0, 9 * 60, 12 * 60, "Fixed")], "exam")
    plan = db.one("SELECT * FROM schedule_plans WHERE id=?", (pid,))
    assert plan["start_date"] == str(start + timedelta(days=7)) and plan["note"] == "exam"
    assert [(r["start_min"], r["end_min"]) for r in db.q("SELECT * FROM schedule_slots WHERE plan_id=?", (pid,))] \
        == [(9 * 60, 12 * 60)]
    with pytest.raises(ValueError):  # may not overlap the running schedule
        tracking.update_schedule(db, pid, T + timedelta(days=3), 1, [(0, 60, 120, "")])
    with pytest.raises(Exception):  # nor be moved into the past
        db.x("UPDATE schedule_plans SET start_date=? WHERE id=?", (str(T - timedelta(days=1)), pid))
    tracking.delete_schedule(db, pid)
    assert db.scalar("SELECT COUNT(*) FROM schedule_slots WHERE plan_id=?", (pid,)) == 0
    # the schedule that already started stays locked, in Python and in SQL
    with pytest.raises(Exception):
        tracking.update_schedule(db, cur, T, 1, [(T.weekday(), 9 * 60, 12 * 60, "")])
    with pytest.raises(Exception):
        tracking.delete_schedule(db, cur)
    with pytest.raises(Exception):
        db.x("DELETE FROM schedule_slots WHERE plan_id=?", (cur,))
    assert db.scalar("SELECT COUNT(*) FROM schedule_slots WHERE plan_id=?", (cur,)) == 1


def test_yesterday_can_be_logged_until_noon(db):
    from datetime import datetime
    y = T - timedelta(days=1)
    assert tracking.log_open_day(datetime(2026, 5, 4, 11, 59)) == date(2026, 5, 3)
    assert tracking.log_open_day(datetime(2026, 5, 4, 12, 0)) == date(2026, 5, 4)
    g = tasks.create_task(db, "Goal", start=y, due=T + timedelta(days=10))
    a = tasks.create_task(db, "Leaf", g, est_minutes=120)
    morning = tracking.log_open_day() == y
    if morning:
        tracking.log_work(db, a, 30, day=y)
        lid = db.scalar("SELECT id FROM work_logs WHERE day=?", (str(y),))
        db.x("UPDATE work_logs SET minutes=45 WHERE id=?", (lid,))  # the trigger agrees with Python
        assert str(y) not in tracking.finalize_days(db)  # yesterday is scored only at noon
    else:
        with pytest.raises(ValueError):
            tracking.log_work(db, a, 30, day=y)
        db.x("INSERT INTO work_logs(task_id,day,minutes) VALUES(?,?,?)", (a, str(y), 30))
        with pytest.raises(Exception):
            db.x("UPDATE work_logs SET minutes=45 WHERE day=?", (str(y),))
    with pytest.raises(ValueError):  # the day before yesterday is always locked
        tracking.log_work(db, a, 30, day=T - timedelta(days=2))
    with pytest.raises(ValueError):  # and the future is not loggable
        tracking.log_work(db, a, 30, day=T + timedelta(days=1))


def test_report_and_rewards(db):
    db.set_setting("default_capacity", 60)
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=10))
    a = tasks.create_task(db, "Leaf", g, est_minutes=60)
    plan = planner.ensure_plan(db, T)
    assert plan == {a: 60}
    tracking.log_work(db, a, 40)
    rep = tracking.build_report(db, T)
    assert rep["items"][0]["status"] == "partial"
    earned = tracking.complete_task(db, a)
    assert earned and tasks.Tree(db).get(g).done  # parent auto-completed
    assert tracking.balance(db) > 0
    rep = tracking.build_report(db, T)
    assert rep["items"][0]["status"] == "done" and rep["score"] == 100
    tracking.reopen_task(db, a)
    assert tracking.balance(db) == 0


def test_suggest_due_and_stats(db):
    db.set_setting("default_capacity", 120)
    d = planner.suggest_due(db, T, 600)
    assert T + timedelta(days=4) <= d <= T + timedelta(days=10)
    tasks.create_task(db, "X", start=T, due=T + timedelta(days=2))
    assert stats.insights(db) is not None
    assert len(stats.daily_series(db, 7)) == 7


def test_replan_uses_remaining_session_time(db):
    # a schedule starting today whose only session is already over -> nothing left to plan today
    wd = T.weekday()
    tracking.create_schedule(db, T, 1, [(wd, 0, 1, "past")])
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=10))
    tasks.create_task(db, "Leaf", g, est_minutes=120)
    assert planner.replan_today(db) == {}
    proj = planner.project(db)
    assert proj.finish  # still finishes, using future days


def test_reopen_undoes_cascade_but_keeps_earlier_finished(db):
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=10))
    a = tasks.create_task(db, "A", g, est_minutes=60)
    b = tasks.create_task(db, "B", g, est_minutes=60)
    b1 = tasks.create_task(db, "B1", b, est_minutes=30)
    b2 = tasks.create_task(db, "B2", b, est_minutes=30)
    tracking.complete_task(db, b1)                       # really finished earlier
    db.x("UPDATE tasks SET completed_at=datetime('now','localtime','-1 hour') WHERE id=?", (b1,))
    tracking.complete_task(db, g)                        # mistake: whole goal ticked -> everything done
    tr = tasks.Tree(db)
    assert all(x.done for x in tr.get(g).walk())
    assert tracking.balance(db) > 0

    n = tracking.reopen_task(db, g)
    tr = tasks.Tree(db)
    st = {x.title: x.done for x in tr.get(g).walk()}
    assert st == {"Goal": False, "A": False, "B": False, "B1": True, "B2": False} and n == 4
    assert tr.get(a) and db.scalar("SELECT count(*) FROM reward_ledger WHERE key=?", (f"goal:{g}",)) == 0

    # reopening one leaf reopens its parents too
    tracking.complete_task(db, b2)                       # B's parts are done, but phase A is still open...
    assert not tasks.Tree(db).get(b).done                # ...so phase B waits
    tracking.complete_task(db, a)                        # finishing A lets B (and then the goal) complete
    assert tasks.Tree(db).get(b).done and tasks.Tree(db).get(g).done
    tracking.reopen_task(db, b1)
    tr = tasks.Tree(db)
    assert not tr.get(b1).done and not tr.get(b).done and tr.get(b2).done


def test_unlogged_minutes_suggests_real_time_only(db):
    from datetime import datetime as dt
    now = dt.now().replace(second=0, microsecond=0)
    if now.hour == 0 and now.minute < 50:
        pytest.skip("too close to midnight for a same-day session")
    g = tasks.create_task(db, "G", start=T, due=T + timedelta(days=5))
    a = tasks.create_task(db, "A", g, est_minutes=120)
    assert tracking.unlogged_minutes(db) == 0          # not checked in: nothing to suggest (not the 2h estimate)
    start = now - timedelta(minutes=40)
    db.x("INSERT INTO work_sessions(day, started_at, ended_at) VALUES(?,?,?)",
         (T.isoformat(), start.isoformat(sep=" "), now.isoformat(sep=" ")))
    assert tracking.unlogged_minutes(db) == 40
    tracking.log_work(db, a, 25)
    tracking.complete_task(db, a)                       # finishing never adds time
    assert tracking.unlogged_minutes(db) == 15
    assert db.scalar("SELECT SUM(minutes) FROM work_logs") == 25


def test_finished_means_full_progress_and_nothing_left(db):
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=9))
    a = tasks.create_task(db, "A", g, est_minutes=120)
    tasks.create_task(db, "B", g, est_minutes=120)
    tracking.log_work(db, a, 60)
    tracking.complete_task(db, a)                      # finished in 1h instead of 2h
    tr = tasks.Tree(db)
    assert tr.get(a).progress == 1.0 and tr.get(a).remaining == 0
    assert tr.get(g).remaining == 120                  # only B is left, not 3h
    assert tr.get(g).total_logged == 60                # real time, not the estimate
    tracking.reopen_task(db, a)
    tr = tasks.Tree(db)
    assert tr.get(a).progress < 1 and tr.get(a).remaining == 60


def test_phases_in_order_parts_in_any_order(db):
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=20))   # grand task: phases (seq)
    p1 = tasks.create_task(db, "Phase 1", g, est_minutes=60)
    p2 = tasks.create_task(db, "Phase 2", g, est_minutes=60)                 # sub task: parts in any order
    x = tasks.create_task(db, "Part x", p2, est_minutes=30)
    y = tasks.create_task(db, "Part y", p2, est_minutes=30)
    tr = tasks.Tree(db)
    assert tr.get(g).mode == "seq" and tr.get(p2).mode == "par"
    with pytest.raises(tracking.OrderError, match="Phase 1"):
        tracking.complete_task(db, p2)                   # can't finish phase 2 before phase 1
    tracking.log_work(db, x, 20)                         # working ahead is allowed
    tracking.complete_task(db, y)                        # parts of a sub task: any order
    tracking.complete_task(db, x)
    assert not tasks.Tree(db).get(p2).done               # waits for phase 1
    tracking.complete_task(db, p1)
    tr = tasks.Tree(db)
    assert tr.get(p2).done and tr.get(g).done


def test_other_work_counts_half_and_reminder(db):
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=2))
    a = tasks.create_task(db, "Today task", g, est_minutes=120)
    later = tasks.create_task(db, "Later", start=T + timedelta(days=5), due=T + timedelta(days=12))
    tasks.create_task(db, "Later part", later, est_minutes=120)
    plan = planner.ensure_plan(db, T, tasks.Tree(db), planner.Capacity(db))
    assert a in plan and "Today task" in tracking.today_reminder(db)
    p = sum(plan.values())
    later_leaf = tasks.Tree(db).get(later).children[0].id
    tracking.log_work(db, later_leaf, p)                 # did other work for the whole planned time
    rep = tracking.build_report(db, T)
    assert rep["other_minutes"] == p and rep["other_credit"] == p // 2
    assert abs(rep["adherence"] - 0.5) < 0.01            # half credit, not zero
    tracking.log_work(db, a, p)
    tracking.complete_task(db, a)
    assert tracking.today_reminder(db) == ""


def test_drag_reorder_siblings_and_dates_follow(db):
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=29))
    a = tasks.create_task(db, "A", g, est_minutes=600)
    b = tasks.create_task(db, "B", g, est_minutes=600)
    c = tasks.create_task(db, "C", g, est_minutes=600)
    tasks.reorder(db, g, tasks.move_item([a, b, c], 2, 0))  # drag C to the top
    tr = tasks.Tree(db)
    assert [x.id for x in sorted(tr.get(g).children, key=lambda x: x.position)] == [c, a, b]
    assert tr.get(c).start == T and tr.get(c).due < tr.get(a).start  # phases: dates follow the order
    assert tr.get(b).due == T + timedelta(days=29)


def test_reorder_only_the_visible_goals(db):
    g1, g2, g3, g4 = (tasks.create_task(db, n, start=T) for n in ("G1", "G2", "G3", "G4"))
    db.x("UPDATE tasks SET status='done' WHERE id=?", (g2,))  # hidden under "Active"
    tasks.reorder(db, None, [g4, g1, g3])
    order = [r["id"] for r in db.q("SELECT id FROM tasks WHERE parent_id IS NULL ORDER BY position")]
    assert order == [g4, g2, g1, g3]


def test_quick_add_parses_effort_bullets_and_nesting(db):
    assert tasks.parse_duration("2h") == 120 and tasks.parse_duration("1h30") == 90
    assert tasks.parse_duration("1,5h") == 90 and tasks.parse_duration("45min") == 45
    assert tasks.parse_duration("3") is None  # a bare number is part of the title ("Chapter 3")
    assert tasks.parse_quick("Write intro 2h") == [(0, "Write intro", 120)]
    assert tasks.parse_quick("Chapter 3") == [(0, "Chapter 3", None)]
    g = tasks.create_task(db, "Thesis", start=T, due=T + timedelta(days=30))
    pasted = "- Research 4h\n    - Read papers 2h\n    - Notes 30m\n- Write\n\tIntro 1h\n\tBody 3h\nSubmit"
    ids = tasks.quick_add(db, g, pasted)
    tr = tasks.Tree(db)
    shape = [(tr.get(i).parent_id, tr.get(i).title, tr.get(i).est_minutes) for i in ids]
    assert shape == [(g, "Research", 240), (ids[0], "Read papers", 120), (ids[0], "Notes", 30),
                     (g, "Write", 60), (ids[3], "Intro", 60), (ids[3], "Body", 180), (g, "Submit", 60)]


def test_move_task_to_another_goal(db):
    g1 = tasks.create_task(db, "Thesis", start=T, due=T + timedelta(days=20), color=1)
    g2 = tasks.create_task(db, "Website", start=T, due=T + timedelta(days=10), color=4)
    a = tasks.create_task(db, "Write", g1, est_minutes=300)
    a1 = tasks.create_task(db, "Intro", a, est_minutes=60)
    b = tasks.create_task(db, "Design", g2, est_minutes=120)
    tasks.reparent(db, a, g2)
    tr = tasks.Tree(db)
    assert tr.get(a).parent_id == g2 and tr.get(a1).parent_id == a  # the subtree comes along
    assert tr.get(a).color == 4 and tr.get(a1).color == 4             # and takes the goal's colour
    assert [c.id for c in sorted(tr.get(g2).children, key=lambda x: x.position)] == [b, a]
    assert tr.get(a).due <= T + timedelta(days=10)                     # dates follow the new goal
    with pytest.raises(ValueError):
        tasks.reparent(db, a, a1)  # not inside itself
    with pytest.raises(ValueError):
        tasks.reparent(db, g1, g2)  # goals stay goals
    db.x("UPDATE tasks SET status='done' WHERE id=?", (g1,))
    with pytest.raises(ValueError):
        tasks.reparent(db, b, g1)  # open work can't go into a finished goal


def test_day_with_nothing_planned_is_attendance_only(db):
    y = T - timedelta(days=1)
    pid = db.x("INSERT INTO schedule_plans(start_date,end_date) VALUES(?,?)", (str(y), str(y + timedelta(days=6))))
    db.x("INSERT INTO schedule_slots(plan_id,weekday,start_min,end_min) VALUES(?,?,?,?)", (pid, y.weekday(), 0, 1439))
    tasks.create_task(db, "Goal", start=y, due=T + timedelta(days=5))  # would have been planned
    db.x("INSERT INTO work_sessions(day,started_at,ended_at) VALUES(?,?,?)",
         (str(y), f"{y} 00:00:00", f"{y} 23:59:00"))
    # checked in the whole session, but the app made no plan that day: none is invented afterwards
    rep = tracking.build_report(db, y)
    assert rep["planned"] == 0 and planner.get_plan(db, y) is None
    assert rep["attendance"] > 0.99 and rep["score"] == tracking.ATTENDANCE_ONLY_CAP
    assert "Attendance only" in rep["verdict"]


def test_faster_than_estimate_needs_real_work(db):
    T = date.today()
    g = tasks.create_task(db, "Goal", start=T, due=T, mode="par")       # due today: no "early" credits
    cheat = tasks.create_task(db, "Cheat", g, est_minutes=300)
    real = tasks.create_task(db, "Real", g, est_minutes=300)
    tracking.log_work(db, cheat, 1)                                      # 1 minute, then "done"
    tracking.complete_task(db, cheat)
    assert not any("faster" in r["reason"] for r in tracking.ledger(db))
    tracking.log_work(db, real, 150)                                     # half the estimate: genuinely faster
    tracking.complete_task(db, real)
    assert any("faster" in r["reason"] for r in tracking.ledger(db))
    assert tracking.complete_task(db, real) == []                        # never rewarded twice


def test_reopen_withdraws_rewards_and_reopens_parents(db):
    T = date.today()
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=9), mode="par")
    a = tasks.create_task(db, "A", g, est_minutes=60)
    b = tasks.create_task(db, "B", g, est_minutes=60)
    tracking.complete_task(db, a)
    tracking.complete_task(db, b)                                        # finishes the goal too
    tree = tasks.Tree(db)
    assert tree.get(g).done and tracking.balance(db) > 0
    assert tracking.reopen_task(db, b) == 2                              # B and its goal; A stays done
    tree = tasks.Tree(db)
    assert tree.get(a).done and not tree.get(b).done and not tree.get(g).done
    assert not db.one("SELECT 1 FROM reward_ledger WHERE key IN (?,?)", (f"task:{b}", f"goal:{g}"))
    assert db.one("SELECT 1 FROM reward_ledger WHERE key=?", (f"task:{a}",))


def test_streak_skips_exception_days_and_stops_at_a_bad_day(db):
    T = date.today()
    for back, score in ((1, 90), (2, -1), (3, 80), (4, 60), (5, 95)):
        db.x("INSERT INTO daily_reports(day,score,planned,worked,data,finalized_at) VALUES(?,?,0,0,'{}','')",
             (str(T - timedelta(days=back)), score))
    assert tracking.streak(db, T) == 2                                   # 90, (exception), 80, then 60 breaks it
    assert tracking.streak(db, T - timedelta(days=5)) == 1


def test_backups_leave_the_cloud_token_out(db, tmp_path):
    import sqlite3
    db.set_setting("cloud_url", "libsql://x.turso.io")
    db.set_setting("cloud_token", "secret")
    db.backup_to(tmp_path / "b.db")
    c = sqlite3.connect(tmp_path / "b.db")
    keys = {k: v for k, v in c.execute("SELECT key, value FROM settings")}
    assert "cloud_token" not in keys and keys["cloud_url"] == "libsql://x.turso.io"
    assert db.get_setting("cloud_token") == "secret"                     # the live database keeps it
