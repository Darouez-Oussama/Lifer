"""Tests for planning helpers, habits, notes, backups, reminders and calendar export."""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from momentum import backup, coach, habits, notes, planner, reminders, tasks, tracking  # noqa: E402
from momentum.db import Database  # noqa: E402

T = date.today()


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "t.db")


def full_plan(db, day=T):
    """Today's plan for the whole day (locking a schedule late in the day re-plans only the time left)."""
    plan, cap = planner.compute_plan(db, day)
    planner._store(db, day, plan, cap)
    return plan


def lock_week(db, start=None, slots=None):
    start = start or T
    slots = slots or [(wd, 9 * 60, 12 * 60, "Deep work") for wd in range(7)]
    return tracking.create_schedule(db, start, 1, slots)


def test_exception_day_not_scored_and_limited(db):
    lock_week(db)
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=10))
    tasks.create_task(db, "Part", g, est_minutes=600)
    assert full_plan(db)
    coach.add_exception(db, T, "sick", "flu")
    assert planner.get_plan(db, T) == {}                       # nothing planned on a sick day
    rep = tracking.build_report(db, T)
    assert rep["score"] is None and rep["exception"] == "sick" and "Sick day" in rep["verdict"]
    assert planner.Capacity(db).cap(T) == 0
    with pytest.raises(ValueError, match="already"):
        coach.add_exception(db, T)
    with pytest.raises(ValueError, match="Past"):
        coach.add_exception(db, T - timedelta(days=1))
    # monthly limit (2 by default): two more days in this month, if the month has room
    later = [T + timedelta(days=i) for i in (1, 2) if (T + timedelta(days=i)).month == T.month]
    if len(later) == 2:
        coach.add_exception(db, later[0], "holiday")
        with pytest.raises(ValueError, match="exception day"):
            coach.add_exception(db, later[1])
    coach.remove_exception(db, T)
    assert planner.Capacity(db).cap(T) == 180 and planner.get_plan(db, T) is not None   # re-planned


def test_schedule_status(db):
    assert coach.schedule_status(db)["state"] == "none"
    lock_week(db)
    st = coach.schedule_status(db)
    assert st["state"] == "ok" and st["days_left"] == 6
    lock_week(db, T + timedelta(days=7))
    assert coach.schedule_status(db)["days_left"] == 13


def test_time_blocks_fill_sessions_in_deadline_order(db):
    lock_week(db, slots=[(wd, 9 * 60, 10 * 60, "") for wd in range(7)] +
              [(wd, 14 * 60, 15 * 60, "") for wd in range(7)])
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=1), mode="par")
    a = tasks.create_task(db, "Urgent", g, est_minutes=90, start=T, due=T, manual=True)
    b = tasks.create_task(db, "Later", g, est_minutes=120)
    full_plan(db)
    blocks = coach.time_blocks(db, T, from_now=False)
    assert blocks and blocks[0].task.id == a and blocks[0].start == 9 * 60
    assert all(9 * 60 <= x.start < 10 * 60 or 14 * 60 <= x.start < 15 * 60 for x in blocks)
    assert sum(x.minutes for x in blocks) <= 120
    assert {x.task.id for x in blocks} <= {a, b}


def test_focus_timer_checks_in_and_returns_minutes(db):
    g = tasks.create_task(db, "G", start=T, due=T + timedelta(days=3))
    a = tasks.create_task(db, "A", g, est_minutes=60)
    assert coach.start_timer(db, a) is True and tracking.open_session(db)
    started = (datetime.now() - timedelta(minutes=25)).replace(microsecond=0)
    if started.date() != T:
        pytest.skip("too close to midnight")
    db.set_setting("timer_started", started.isoformat(sep=" "))
    tid, mins = coach.stop_timer(db)
    assert tid == a and 24 <= mins <= 26 and coach.timer_state(db) is None


def test_estimate_suggestion_scales_open_tasks(db):
    g = tasks.create_task(db, "G", start=T, due=T + timedelta(days=30), mode="par")
    for i in range(5):
        t = tasks.create_task(db, f"done {i}", g, est_minutes=60)
        tracking.log_work(db, t, 90)
        tracking.complete_task(db, t)
    o = tasks.create_task(db, "open", g, est_minutes=100)
    s = coach.estimate_suggestion(db)
    assert s and abs(s["ratio"] - 1.5) < 0.01 and s["changes"][0][0].id == o and s["changes"][0][2] == 150
    coach.dismiss_estimates(db, s["ratio"])
    assert coach.estimate_suggestion(db) is None
    coach.apply_estimates(db, s["changes"])
    assert tasks.Tree(db).get(o).est_minutes == 150


def test_risk_info_and_extend_deadline(db):
    lock_week(db, slots=[(wd, 9 * 60, 10 * 60, "") for wd in range(7)])
    g = tasks.create_task(db, "Too big", start=T, due=T + timedelta(days=3))
    tasks.create_task(db, "Huge part", g, est_minutes=600)
    tr = tasks.Tree(db)
    proj = planner.project(db, tr)
    info = coach.risk_info(db, tr.get(g), proj, planner.Capacity(db))
    assert info and info["late_days"] > 0 and info["extra_per_day"] > 0 and info["drop"]
    coach.extend_deadline(db, g, info["suggested_due"], "too ambitious")
    assert tasks.Tree(db).get(g).due == info["suggested_due"]
    assert db.scalar("SELECT count(*) FROM deadline_changes WHERE task_id=?", (g,)) == 1


def test_habits_streak_week_target_reward(db):
    h = habits.create_habit(db, "Gym", per_week=2)
    ok, credits = habits.toggle(db, h, T)
    assert ok and credits == 0
    if T.weekday() > 0:                                       # yesterday is in the same week -> target met
        ok, credits = habits.toggle(db, h, T - timedelta(days=1))
        assert credits == habits.WEEK_REWARD and tracking.balance(db) == habits.WEEK_REWARD
        habits.toggle(db, h, T)                               # uncheck -> reward withdrawn
        assert tracking.balance(db) == 0
    with pytest.raises(ValueError):
        habits.toggle(db, h, T - timedelta(days=3))
    d = habits.create_habit(db, "Read", per_week=7)
    habits.toggle(db, d, T - timedelta(days=1))
    habits.toggle(db, d, T)
    st = habits.status(db, {"id": d, "per_week": 7})
    assert st["streak"] == 2 and st["today"] and st["unit"] == "day"


def test_inbox_and_notes(db):
    i = notes.capture(db, "  call the driving school ")
    assert notes.inbox(db)[0]["text"] == "call the driving school" and notes.inbox_count(db) == 1
    notes.discard(db, i)
    assert notes.inbox_count(db) == 0
    t = tasks.create_task(db, "T", start=T, due=T + timedelta(days=2))
    notes.add_note(db, t, "chapter 3 is hard", "example.com/rules")
    assert notes.notes_of(db, t)[0]["url"] == "https://example.com/rules"
    with pytest.raises(ValueError):
        notes.add_note(db, t, "", "not a link")


def test_auto_backup_once_a_day_and_prunes(db):
    p = backup.auto_backup(db)
    assert p and p.exists() and backup.auto_backup(db) is None
    folder = backup.backup_dir(db)
    for i in range(20):
        (folder / f"auto-2000-01-{i + 1:02d}.db").write_bytes(b"x")
    backup.auto_backup(db)
    assert len(list(folder.glob("auto-*.db"))) == backup.KEEP


def test_reminders_and_ics(db):
    lock_week(db, slots=[(wd, 9 * 60, 12 * 60, "Deep work") for wd in range(7)])
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=2))
    tasks.create_task(db, "Part", g, est_minutes=300)
    full_plan(db)
    early = datetime.combine(T, datetime.min.time())
    rs = reminders.upcoming(db, since=early, days=3)
    keys = [r.key for r in rs]
    assert f"s:{T}:540" in keys and f"e:{T}:720" in keys and f"dl:{T + timedelta(days=1)}" in keys
    first = next(r for r in rs if r.key == f"s:{T}:540")
    assert (first.when.hour, first.when.minute) == (8, 50) and "Part" in first.body
    assert len({r.id for r in rs}) == len(rs)
    db.set_setting("notif_sessions", "0")
    assert not any(r.key.startswith("s:") for r in reminders.upcoming(db, since=early, days=3))
    db.set_setting("notif_enabled", "0")
    assert reminders.upcoming(db, since=early) == []
    ics = reminders.export_ics(db)
    assert ics.startswith("BEGIN:VCALENDAR") and "RRULE:FREQ=WEEKLY" in ics and "Goal deadline: Goal" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))


def test_notification_prefs_stay_on_device(db):
    from momentum.db import is_local_setting
    assert is_local_setting("notif_sessions") and is_local_setting("cloud_token")
    assert not is_local_setting("saving_for")


def test_weekly_review_and_reward(db):
    ws = coach.week_start(T)
    g = tasks.create_task(db, "G", start=T, due=T + timedelta(days=5))
    a = tasks.create_task(db, "A", g, est_minutes=60)
    tracking.log_work(db, a, 30)
    rv = coach.week_review(db, ws)
    assert rv["worked"] >= 30 and rv["goals"][0]["minutes"] == 30 and not rv["done"]
    assert coach.complete_review(db, ws) == 15 and coach.complete_review(db, ws) == 0
    assert coach.week_review(db, ws)["done"]


def test_savings_goal(db):
    rid = db.scalar("SELECT id FROM reward_catalog ORDER BY cost DESC LIMIT 1")
    coach.set_savings(db, rid)
    s = coach.savings(db)
    assert s["pct"] == 0 and s["left"] == s["reward"]["cost"]


def test_energy_profile(db):
    tracking.check_in(db)
    tracking.check_out(db)
    sid = coach.last_closed_session(db)["id"]
    coach.set_energy(db, sid, 4)
    prof = coach.energy_profile(db)
    assert prof["count"] == 1 and 4 in [v for v in prof["parts"].values() if v]


def test_desktop_notifier_sends_each_reminder_once(tmp_path, monkeypatch):
    monkeypatch.setenv("MOMENTUM_DATA", str(tmp_path))
    Database()  # creates the database in the data folder
    sent = []
    monkeypatch.setattr(reminders, "notify_desktop", lambda t, b, icon=None: sent.append(t) or True)
    due = reminders.Reminder("x:1", datetime.now() - timedelta(minutes=2), "Session starts", "First: A")
    old = reminders.Reminder("x:2", datetime.now() - timedelta(hours=2), "Too old", "")
    monkeypatch.setattr(reminders, "upcoming", lambda db, since=None, days=7: [r for r in (due, old) if r.when > since])
    reminders.run_notifier(once=True)
    reminders.run_notifier(once=True)
    assert sent == ["Session starts"]
    assert not (tmp_path / "notifier.pid").exists()


def test_desktop_autostart_entry(tmp_path, monkeypatch):
    from momentum import desktop
    monkeypatch.setattr(desktop, "AUTOSTART", tmp_path / "autostart" / "lifer-notifier.desktop")
    monkeypatch.delenv("MOMENTUM_DATA", raising=False)
    monkeypatch.setattr(desktop, "stop", lambda: None)  # never signal a real helper from a test
    assert not desktop.enabled()
    desktop.enable(start_now=False)
    text = desktop.AUTOSTART.read_text()
    assert "--notifier" in text and "NoDisplay=true" in text
    assert desktop.enabled()
    desktop.disable()
    assert not desktop.enabled()


def test_renamed_app_adopts_old_data_folder(tmp_path):
    """Lifer used to be Momentum: its data folder is moved once, and never while the old app runs."""
    from momentum.db import adopt_old_folder
    old = tmp_path / "Momentum"
    old.mkdir()
    Database(old / "momentum.db").set_setting("user_name", "Sam")
    new = adopt_old_folder(tmp_path)
    assert new == tmp_path / "Lifer" and not old.exists()
    assert Database(new / "momentum.db").get_setting("user_name") == "Sam"
    assert adopt_old_folder(tmp_path) == new  # already moved: nothing else happens


def test_renamed_app_keeps_old_folder_while_old_helper_runs(tmp_path):
    import os
    from momentum.db import adopt_old_folder
    old = tmp_path / "Momentum"
    old.mkdir()
    (old / "notifier.pid").write_text(str(os.getppid()))  # a live process that is not us
    assert adopt_old_folder(tmp_path) == old and old.exists()
    assert adopt_old_folder(tmp_path / "fresh") == tmp_path / "fresh" / "Lifer"  # nothing old: new folder


def test_old_momentum_autostart_entry_is_replaced(tmp_path, monkeypatch):
    from momentum import desktop
    monkeypatch.setattr(desktop, "AUTOSTART", tmp_path / "autostart" / "lifer-notifier.desktop")
    monkeypatch.delenv("MOMENTUM_DATA", raising=False)
    monkeypatch.setattr(desktop, "stop", lambda: None)
    old = tmp_path / "autostart" / "momentum-notifier.desktop"
    old.parent.mkdir(parents=True)
    old.write_text("[Desktop Entry]\nName=Momentum reminders\nExec=/old/Momentum --notifier\n")
    assert desktop.enabled()
    assert not old.exists()
    assert "Name=Lifer reminders" in desktop.AUTOSTART.read_text()


def test_undo_delete_brings_back_the_subtree_plan_and_rewards(db):
    from momentum import planner, tracking
    from datetime import timedelta
    T = date.today()
    db.set_setting("default_capacity", 120)
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=5), mode="par")
    a = tasks.create_task(db, "Part A", g, est_minutes=60)
    b = tasks.create_task(db, "Part B", g, est_minutes=60)
    plan = planner.ensure_plan(db, T)
    tracking.log_work(db, b, 30)
    tracking.complete_task(db, b)
    credits = tracking.balance(db)
    assert credits > 0 and a in plan

    undo = tasks.delete_task(db, g)
    assert tasks.Tree(db).get(g) is None and tracking.balance(db) == 0
    assert a not in (planner.get_plan(db, T) or {})

    tasks.restore_task(db, undo)
    tr = tasks.Tree(db)
    assert tr.get(g) and tr.get(a) and tr.get(b).done
    assert tracking.balance(db) == credits
    assert planner.get_plan(db, T) == plan


def test_undo_removed_log_and_inbox_item(db):
    from momentum import notes, tracking
    g = tasks.create_task(db, "Goal", start=date.today())
    tracking.log_work(db, g, 25, note="draft")
    lid = db.scalar("SELECT id FROM work_logs")
    row = tracking.delete_log(db, lid)
    assert db.scalar("SELECT COUNT(*) FROM work_logs") == 0
    tracking.restore_log(db, row)
    r = db.one("SELECT * FROM work_logs")
    assert (r["id"], r["minutes"], r["note"]) == (lid, 25, "draft")

    notes.capture(db, "call the bank")
    iid = db.scalar("SELECT id FROM inbox")
    item = notes.discard(db, iid)
    notes.restore(db, item)
    assert db.scalar("SELECT text FROM inbox WHERE id=?", (iid,)) == "call the bank"


def test_search_finds_tasks_notes_and_inbox_ignoring_case_and_accents(db):
    from momentum import search
    g = tasks.create_task(db, "Étude de marché", start=date.today())
    a = tasks.create_task(db, "Interview clients", g, est_minutes=60)
    notes.add_note(db, a, "Call Marie about the market study")
    notes.capture(db, "market idea: newsletter")
    hits = search.search(db, "etude")
    assert [(h.kind, h.title) for h in hits] == [("goal", "Étude de marché")]
    kinds = {(h.kind, h.task_id) for h in search.search(db, "MARKET")}
    assert ("note", a) in kinds and any(k == "inbox" for k, _ in kinds)
    assert search.search(db, "interview CLIENTS")[0].goal_id == g  # every word must match
    assert search.search(db, "   ") == []
    tasks.delete_task(db, a)
    assert not any(h.task_id == a for h in search.search(db, "interview"))


def test_dragged_day_order_drives_the_time_blocks(db):
    lock_week(db)
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=30), mode="par")
    a = tasks.create_task(db, "A", g, est_minutes=60)
    b = tasks.create_task(db, "B", g, est_minutes=60)
    full_plan(db)
    plan = planner.get_plan(db, T)
    assert a in plan and b in plan
    first = [blk.task.id for blk in coach.time_blocks(db, T, from_now=False)]
    coach.set_day_order(db, T, list(reversed(first)))           # drag the last one to the top
    assert [blk.task.id for blk in coach.time_blocks(db, T, from_now=False)] == list(reversed(first))
    assert coach.day_order(db, T) == list(reversed(first))
    db.set_setting(f"daily_order_{T - timedelta(days=30)}", "1,2")
    coach.forget_old_orders(db)                                  # old days are cleaned up, today stays
    assert db.get_setting(f"daily_order_{T - timedelta(days=30)}") == ""
    assert coach.day_order(db, T)


def test_pomodoro_rhythm_leaves_breaks_out_of_the_log(db):
    assert coach.pomodoro_phase(0)[:2] == ("work", 1)
    assert coach.pomodoro_phase(25 * 60)[:3] == ("break", 1, 5 * 60)
    assert coach.pomodoro_phase(31 * 60)[:2] == ("work", 2)
    assert coach.pomodoro_work_minutes(70 * 60) == 25 + 25 + 10   # two rounds, then 10 min of the third
    assert coach.pomodoro_work_minutes(28 * 60) == 25             # during a break
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=5))
    t = tasks.create_task(db, "Write", g, est_minutes=120)
    db.set_setting("pomodoro", "1")
    coach.start_timer(db, t)
    assert coach.timer_is_pomodoro(db)
    started = datetime.now() - timedelta(minutes=62)
    if started.date() == T:
        db.set_setting("timer_started", started.isoformat(timespec="seconds"))
        db.set_setting("notif_enabled", "1")
        alerts = [r for r in reminders.upcoming(db, days=0) if r.key.startswith(("pb:", "pw:"))]
        assert alerts and alerts[0].when > datetime.now()      # the next switch, not the past ones
        assert coach.stop_timer(db) == (t, 50 + 2)             # 62 min = 25 + 5 + 25 + 5 + 2
        assert not coach.timer_is_pomodoro(db)


def test_badges_unlock_once_and_level_grows_with_earned_credits(db):
    from momentum import achievements
    assert achievements.check(db) == []                          # nothing yet
    g = tasks.create_task(db, "Goal", start=T, due=T + timedelta(days=5))
    t = tasks.create_task(db, "Part", g, est_minutes=60)
    new = [b.key for b in achievements.check(db)]
    assert new == ["first_goal"]
    assert achievements.check(db) == []                          # never twice
    tracking.complete_task(db, t)                                # finishing early completes the goal too
    achievements.check(db)
    keys = set(achievements.unlocked(db))
    assert {"first_goal", "first_done", "early"} <= keys
    for i, s in enumerate((80, -1, 90, 76)):                     # exception day keeps the streak alive
        db.x("INSERT INTO daily_reports(day,score,planned,worked,data,finalized_at) VALUES(?,?,0,0,'{}','')",
             (str(T - timedelta(days=10 - i)), s))
    achievements.check(db)
    assert "streak3" in achievements.unlocked(db) and "streak7" not in achievements.unlocked(db)
    assert achievements.level_of(0)["level"] == 1
    assert achievements.level_of(60)["level"] == 2 and achievements.level_of(239)["level"] == 2
    lv = achievements.level_of(300)
    assert lv["level"] == 3 and lv["left"] == 240 and 0 < lv["pct"] < 1
