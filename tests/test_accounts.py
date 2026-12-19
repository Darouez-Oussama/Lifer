"""Several accounts on one device: the list, separation of data, cloud ownership, reminders."""
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hrana_mock import MockTurso  # noqa: E402
from lifer import backup, reminders, tasks  # noqa: E402
from lifer import db as dbm  # noqa: E402
from lifer.accounts import MAIN, AccountBook  # noqa: E402
from lifer.db import BUSINESS, PERSONAL, Database  # noqa: E402
from lifer.sync import CloudError, CloudSync  # noqa: E402

T = date.today()


@pytest.fixture
def cloud():
    m = MockTurso()
    yield m
    m.close()


def titles(db):
    return sorted(r[0] for r in db.q("SELECT title FROM tasks WHERE deleted=0"))


def test_existing_data_becomes_the_first_account(tmp_path):
    old = Database(tmp_path / "lifer.db")
    tasks.create_task(old, "Thesis", start=T, due=T + timedelta(days=9))
    old.set_setting("user_name", "Sam")
    old.x("DELETE FROM settings WHERE key='account_kind'")       # as written by version 1.0
    old.close()
    book = AccountBook(tmp_path)
    assert [(a.id, a.kind, a.name) for a in book.accounts] == [(MAIN, PERSONAL, "Sam")]
    db = book.open(MAIN)
    assert Path(db.path) == tmp_path / "lifer.db" and titles(db) == ["Thesis"]
    db.close()


def test_accounts_are_separate_and_the_last_one_reopens(tmp_path):
    book = AccountBook(tmp_path)
    first = book.open(MAIN)
    first.set_setting("theme", "light")
    tasks.create_task(first, "Mine", start=T)
    shop = book.create(BUSINESS, "  My   shop ", 3, like=first)
    other = book.create(PERSONAL, "Side project")
    assert shop.name == "My shop"
    with pytest.raises(ValueError):
        book.create(PERSONAL, "my SHOP")
    with pytest.raises(ValueError):
        book.create(PERSONAL, "  ")

    b, c = book.open(shop.id), book.open(other.id)
    assert b.business and not c.business and titles(c) == []
    assert b.get_setting("theme") == "light"                     # starts with the look in use
    tasks.create_task(c, "Theirs", start=T)
    assert titles(first) == ["Mine"] and titles(c) == ["Theirs"]
    assert len({backup.backup_dir(x) for x in (first, b, c)}) == 3
    book.set_active(shop.id)
    for x in (first, b, c):
        x.close()

    again = AccountBook(tmp_path)
    assert again.active.name == "My shop" and len(again.accounts) == 3
    db = again.open(shop.id)
    assert db.business
    again.update(shop.id, "Bakery", 5, db)
    db.close()
    assert AccountBook(tmp_path).get(shop.id).name == "Bakery"


@pytest.mark.parametrize("bad", [None, "{not json", '{"accounts": 3}', '{"accounts": [{"id": "../x", "kind": "personal"}]}'])
def test_a_lost_or_broken_list_is_rebuilt_from_the_files(tmp_path, bad):
    book = AccountBook(tmp_path)
    book.open(MAIN).close()
    shop = book.create(BUSINESS, "Shop", 4)
    if bad is None:
        book.file.unlink()
    else:
        book.file.write_text(bad)
    again = AccountBook(tmp_path)
    if bad and "../x" in bad:                                     # nothing valid in it: never an empty list
        assert [a.id for a in again.accounts] == [MAIN]
        return
    assert {(a.id, a.kind) for a in again.accounts} == {(MAIN, PERSONAL), (shop.id, BUSINESS)}
    assert again.get(shop.id).name == "Shop" and again.get(shop.id).color == 4


def test_remove_keeps_the_files_aside(tmp_path):
    book = AccountBook(tmp_path)
    book.open(MAIN).close()
    with pytest.raises(ValueError):
        book.remove(MAIN)                                         # the only one
    shop = book.create(BUSINESS, "Shop")
    with pytest.raises(ValueError):
        book.remove(MAIN)                                         # open now
    db = book.open(shop.id)
    db.set_setting("user_name", "kept")
    backup.auto_backup(db)
    db.close()
    kept = book.remove(shop.id)
    assert [a.id for a in AccountBook(tmp_path).accounts] == [MAIN]
    assert Database(kept / "lifer.db").get_setting("user_name") == "kept"
    assert list((kept / "backups").glob("*.db")) and not (tmp_path / "accounts" / shop.id).exists()

    # the first account can go too, and does not come back
    new = book.create(PERSONAL, "New me")
    book.set_active(new.id)
    book.remove(MAIN)
    book.file.unlink()
    assert [a.id for a in AccountBook(tmp_path).accounts] == [new.id]


def test_a_cloud_database_serves_one_account_of_one_kind(tmp_path, cloud):
    book = AccountBook(tmp_path)
    mine, shop = book.open(MAIN), None
    acc = book.create(BUSINESS, "Shop")
    shop = book.open(acc.id)
    sm, ss = CloudSync(mine), CloudSync(shop)
    tasks.create_task(mine, "Goal", start=T)
    sm.connect(cloud.url, "secret", "upload")
    before = cloud.q("SELECT count(*) FROM _changes")
    with pytest.raises(CloudError, match="personal account"):
        ss.inspect(cloud.url, "secret")
    with pytest.raises(CloudError, match="personal account"):
        ss.connect(cloud.url, "secret", "upload")
    assert cloud.q("SELECT count(*) FROM _changes") == before and not ss.configured

    # a cloud copy written before accounts existed counts as personal
    cloud.conn.execute("DELETE FROM settings WHERE key='account_kind'")
    with pytest.raises(CloudError, match="personal account"):
        ss.inspect(cloud.url, "secret")
    sm.retire()

    # same kind, but already used by another account of this device
    second = book.create(PERSONAL, "Second")
    s2 = CloudSync(book.open(second.id))
    s2.url_taken = lambda url: getattr(book.cloud_owner(url, skip=second.id), "id", None)
    with pytest.raises(CloudError, match=MAIN):
        s2.inspect(cloud.url + "/", "secret")
    assert book.cloud_owner(cloud.url, skip=MAIN) is None


def test_a_prepared_but_unused_cloud_database_is_free(tmp_path, cloud):
    a, b = Database(tmp_path / "a.db", PERSONAL), Database(tmp_path / "b.db", BUSINESS)
    CloudSync(a).inspect(cloud.url, "secret")                     # looked, never connected
    sb = CloudSync(b)
    sb.inspect(cloud.url, "secret")
    sb.connect(cloud.url, "secret", "upload")
    assert cloud.q("SELECT value FROM settings WHERE key='account_kind'") == [("business",)]
    with pytest.raises(CloudError, match="business account"):
        CloudSync(a).inspect(cloud.url, "secret")
    sb.retire()


def test_tables_added_by_an_update_are_fetched(tmp_path, cloud, monkeypatch):
    """A device on an older version skips rows of tables it doesn't know: the update must bring them."""
    a, b = Database(tmp_path / "a.db"), Database(tmp_path / "b.db")
    sa, sb = CloudSync(a), CloudSync(b)
    sa.connect(cloud.url, "secret", "upload")
    sb.connect(cloud.url, "secret", "download")
    for s in (sa, sb):
        s.retire()
    a.close()
    b.close()

    old_schema, old_tables = dbm.SCHEMA, list(dbm.SYNCED_TABLES)
    monkeypatch.setattr(dbm, "SCHEMA", old_schema + "CREATE TABLE IF NOT EXISTS gadgets "
                                                    "(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);")
    monkeypatch.setattr(dbm, "SYNCED_TABLES", old_tables + ["gadgets"])
    a = Database(tmp_path / "a.db")                               # device A updates first and uses the new table
    a.x("INSERT INTO gadgets(name) VALUES(?)", ("lamp",))
    assert CloudSync(a).sync_once()

    monkeypatch.setattr(dbm, "SCHEMA", old_schema)
    monkeypatch.setattr(dbm, "SYNCED_TABLES", old_tables)
    b = Database(tmp_path / "b.db")                               # B, still old, syncs past those changes
    assert CloudSync(b).sync_once()
    b.close()

    monkeypatch.setattr(dbm, "SCHEMA", old_schema + "CREATE TABLE IF NOT EXISTS gadgets "
                                                    "(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL);")
    monkeypatch.setattr(dbm, "SYNCED_TABLES", old_tables + ["gadgets"])
    b = Database(tmp_path / "b.db")                               # B updates
    b.x("INSERT INTO gadgets(name) VALUES(?)", ("made here",))
    assert CloudSync(b).sync_once()
    assert {r[0] for r in b.q("SELECT name FROM gadgets")} == {"lamp", "made here"}
    assert CloudSync(a).sync_once()
    assert {r[0] for r in a.q("SELECT name FROM gadgets")} == {"lamp", "made here"}


def test_a_retired_sync_never_starts_again(tmp_path, cloud):
    db = Database(tmp_path / "a.db")
    s = CloudSync(db)
    s.connect(cloud.url, "secret", "upload")
    assert s.retire(10) and not s._thread.is_alive()
    db.close()
    s.start()
    assert not s._thread.is_alive() and db.closed
    db.close()                                                    # twice is fine


def test_reminders_of_every_account(tmp_path, monkeypatch):
    monkeypatch.setenv("LIFER_DATA", str(tmp_path))
    book = AccountBook(tmp_path)
    book.open(MAIN).close()
    sent = []
    monkeypatch.setattr(reminders, "notify_desktop", lambda t, b, icon=None: sent.append(t) or True)
    due = reminders.Reminder("x:1", datetime.now() - timedelta(minutes=2), "Session starts", "")
    monkeypatch.setattr(reminders, "upcoming", lambda db, since=None, days=7: [due])
    reminders.run_notifier(once=True)
    assert sent == ["Session starts"]                             # one account: no name, same key as before
    assert "x:1" in json.loads((tmp_path / "notifier_sent.json").read_text())

    other = book.create(PERSONAL, "Side project")
    reminders.run_notifier(once=True)
    reminders.run_notifier(once=True)
    assert sent == ["Session starts", "Side project · Session starts"]
    db = book.open(MAIN)
    items = reminders.of_accounts(book, db)
    assert len({r.id for r in items}) == 2 and {r.key for r in items} == {"x:1", f"{other.id}:x:1"}
