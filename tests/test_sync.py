"""Cloud sync tests against a local mock of Turso's HTTP API."""
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hrana_mock import MockTurso  # noqa: E402
from momentum import tasks, tracking  # noqa: E402
from momentum.db import Database  # noqa: E402
from momentum.sync import CloudError, CloudSync  # noqa: E402

T = date.today()


@pytest.fixture
def cloud():
    m = MockTurso()
    yield m
    m.close()


def device(tmp_path, name):
    db = Database(tmp_path / f"{name}.db")
    return db, CloudSync(db)


def titles(db):
    return sorted(r[0] for r in db.q("SELECT title FROM tasks WHERE deleted=0"))


def test_bad_token_and_url(tmp_path, cloud):
    db, s = device(tmp_path, "a")
    with pytest.raises(CloudError, match="token"):
        s.inspect(cloud.url, "wrong")
    with pytest.raises(CloudError, match="reach"):
        s.inspect("http://127.0.0.1:9", "x")


def test_upload_then_second_device_downloads(tmp_path, cloud):
    a, sa = device(tmp_path, "a")
    a.set_setting("user_name", "Oussama")
    g = tasks.create_task(a, "Thesis", start=T, due=T + timedelta(days=20))
    tasks.create_task(a, "Research", g, est_minutes=300)
    tracking.create_schedule(a, T, 1, [(T.weekday(), 9 * 60, 12 * 60, "Morning")])
    assert sa.inspect(cloud.url, "secret") == {"remote_has_data": False, "local_has_data": True}
    sa.connect(cloud.url, "secret", "upload")
    assert sa.pending() == 0
    # the token and device-only settings never reach the cloud
    keys = {r[0] for r in cloud.q("SELECT key FROM settings")}
    assert "user_name" in keys and not any(k.startswith("cloud_") for k in keys) and "theme" not in keys
    assert cloud.q("SELECT count(*) FROM tasks")[0][0] == 2

    b, sb = device(tmp_path, "b")
    info = sb.inspect(cloud.url, "secret")
    assert info == {"remote_has_data": True, "local_has_data": False}
    sb.connect(cloud.url, "secret", "download")
    assert titles(b) == ["Research", "Thesis"]
    assert b.get_setting("user_name") == "Oussama"
    assert b.scalar("SELECT count(*) FROM schedule_slots") == 1
    assert b.get_setting("cloud_token") == "secret"
    # the downloaded schedule is still locked on the new device
    with pytest.raises(Exception, match="locked"):
        b.x("DELETE FROM schedule_slots")


def test_incremental_both_ways(tmp_path, cloud):
    a, sa = device(tmp_path, "a")
    g = tasks.create_task(a, "Gym plan", start=T, due=T + timedelta(days=10))
    sa.connect(cloud.url, "secret", "upload")
    b, sb = device(tmp_path, "b")
    sb.connect(cloud.url, "secret", "download")

    # A edits, B receives
    tasks.update_task(a, g, title="Gym plan v2")
    leaf = tasks.create_task(a, "Leg day", g, est_minutes=60)
    assert sa.pending() >= 2
    pulled = []
    sb.on_pulled = pulled.append
    assert sa.sync_once() and sb.sync_once()
    assert titles(b) == ["Gym plan v2", "Leg day"] and pulled and pulled[0] >= 2

    # B logs work and completes, A receives
    tracking.log_work(b, leaf, 45)
    tracking.complete_task(b, leaf)
    assert sb.sync_once() and sa.sync_once()
    assert a.scalar("SELECT sum(minutes) FROM work_logs") == 45
    assert a.scalar("SELECT status FROM tasks WHERE id=?", (leaf,)) == "done"
    assert tracking.balance(a) == tracking.balance(b) > 0

    # deletes travel too (today's log can be removed)
    lid = b.scalar("SELECT id FROM work_logs")
    tracking.delete_log(b, lid)
    assert sb.sync_once() and sa.sync_once()
    assert a.scalar("SELECT count(*) FROM work_logs") == 0
    # nothing echoes back
    assert sa.pending() == 0 and sb.pending() == 0


def test_offline_changes_wait_and_upload_replaces(tmp_path, cloud):
    a, sa = device(tmp_path, "a")
    sa.connect(cloud.url, "secret", "upload")
    b, sb = device(tmp_path, "b")
    sb.connect(cloud.url, "secret", "download")
    cloud.offline = True
    tasks.create_task(a, "Offline idea", start=T, due=T + timedelta(days=7))
    assert not sa.sync_once() and sa.status == "offline" and sa.pending() > 0
    cloud.offline = False
    assert sa.sync_once() and sa.pending() == 0 and sa.status == "ok"
    assert sb.sync_once() and titles(b) == ["Offline idea"]

    # a third device with its own data chooses to replace the cloud
    c, sc = device(tmp_path, "c")
    tasks.create_task(c, "Fresh start", start=T, due=T + timedelta(days=7))
    assert sc.inspect(cloud.url, "secret") == {"remote_has_data": True, "local_has_data": True}
    sc.connect(cloud.url, "secret", "upload")
    assert sb.sync_once() and titles(b) == ["Fresh start"]
    assert sa.sync_once() and titles(a) == ["Fresh start"]


def test_disconnect_stops_tracking(tmp_path, cloud):
    a, sa = device(tmp_path, "a")
    sa.connect(cloud.url, "secret", "upload")
    sa.disconnect()
    assert not sa.configured and a.get_setting("cloud_token") == ""
    tasks.create_task(a, "Private", start=T, due=T + timedelta(days=7))
    assert sa.pending() == 0


def test_rows_made_offline_on_two_devices_both_survive(tmp_path, cloud):
    """Regression: both devices used to give their new goal the same id, and one silently replaced the other."""
    a, sa = device(tmp_path, "a")
    shared = tasks.create_task(a, "Shared goal", start=T, due=T + timedelta(days=10))
    sa.connect(cloud.url, "secret", "upload")
    b, sb = device(tmp_path, "b")
    sb.connect(cloud.url, "secret", "download")
    assert a.get_setting("cloud_block") != b.get_setting("cloud_block")

    cloud.offline = True
    ga = tasks.create_task(a, "Made on laptop", start=T, due=T + timedelta(days=5))
    gb = tasks.create_task(b, "Made on phone", start=T, due=T + timedelta(days=5))
    la = tasks.create_task(a, "Laptop part", ga, est_minutes=30)
    lb = tasks.create_task(b, "Phone part", gb, est_minutes=30)
    tracking.log_work(a, la, 20)
    tracking.log_work(b, lb, 25)
    assert len({shared, ga, gb}) == 3 and la != lb
    cloud.offline = False

    assert sa.sync_once() and sb.sync_once() and sa.sync_once()
    want = ["Laptop part", "Made on laptop", "Made on phone", "Phone part", "Shared goal"]
    assert titles(a) == titles(b) == want
    for db in (a, b):  # each log still belongs to the task it was logged on
        assert db.scalar("SELECT minutes FROM work_logs WHERE task_id=?", (lb,)) == 25
        assert db.scalar("SELECT minutes FROM work_logs WHERE task_id=?", (la,)) == 20
    # ids made before sync keep working; new ones come from the device's own range
    assert shared < (1 << 40) <= min(ga, gb)


def test_a_days_plan_is_never_merged_from_two_devices(tmp_path, cloud):
    from momentum import planner
    a, sa = device(tmp_path, "a")
    g = tasks.create_task(a, "Goal", start=T, due=T + timedelta(days=10))
    t1 = tasks.create_task(a, "One", g, est_minutes=120)
    t2 = tasks.create_task(a, "Two", g, est_minutes=120)
    sa.connect(cloud.url, "secret", "upload")
    b, sb = device(tmp_path, "b")
    sb.connect(cloud.url, "secret", "download")
    planner._store(a, T, {t1: 90}, 240)           # each device froze its own plan for today
    planner._store(b, T, {t2: 60}, 240)
    assert sa.sync_once() and sb.sync_once() and sa.sync_once()
    pa, pb = planner.get_plan(a, T), planner.get_plan(b, T)
    assert pa == pb and pa in ({t1: 90}, {t2: 60})  # one of the two, never both


def test_offline_is_recognised_in_every_language(tmp_path, cloud):
    from momentum import i18n
    from momentum.sync import CloudOffline
    a, sa = device(tmp_path, "a")
    sa.connect(cloud.url, "secret", "upload")
    try:
        for lang in ("fr", "ar"):
            i18n.set_lang(lang)
            with pytest.raises(CloudOffline):
                sa.inspect("http://127.0.0.1:9", "x")
            cloud.offline = True
            tasks.create_task(a, f"Idea {lang}", start=T, due=T + timedelta(days=3))
            assert not sa.sync_once() and sa.status == "offline"
            cloud.offline = False
    finally:
        i18n.set_lang("en")


def test_backup_before_another_device_replaces_the_cloud(tmp_path, cloud):
    from momentum import backup
    a, sa = device(tmp_path, "a")
    tasks.create_task(a, "Old goal", start=T, due=T + timedelta(days=7))
    sa.connect(cloud.url, "secret", "upload")
    c, sc = device(tmp_path, "c")
    tasks.create_task(c, "Fresh start", start=T, due=T + timedelta(days=7))
    sc.connect(cloud.url, "secret", "upload")                   # c replaces the whole cloud copy
    tasks.create_task(a, "Not sent yet", start=T, due=T + timedelta(days=7))
    assert sa.sync_once()
    assert titles(a) == ["Fresh start", "Not sent yet"]          # pushed before the pull: not lost
    copies = [p for p in backup.list_backups(a) if p.name.startswith("before-cloud-reset-")]
    assert len(copies) == 1                                      # a's replaced data is kept in a copy
    assert "Old goal" in {r[0] for r in Database(copies[0]).q("SELECT title FROM tasks")}


def test_reminder_helper_never_freezes_a_plan(tmp_path):
    from momentum import reminders
    a = Database(tmp_path / "a.db")
    g = tasks.create_task(a, "Goal", start=T, due=T + timedelta(days=10))
    tasks.create_task(a, "Part", g, est_minutes=120)
    reminders.upcoming(a)
    assert a.scalar("SELECT count(*) FROM daily_plan_meta") == 0
