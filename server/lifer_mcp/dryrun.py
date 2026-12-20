"""Previews: run the real domain function on a throwaway in-memory copy of the account and report what changed.

`db.tx()` can't nest, so a savepoint that is rolled back is not possible. A copy is: the same schema, triggers,
views and id block, so the preview gives the same document number, journal rows and stock moves as the real call."""
import sqlite3
from collections import Counter
from typing import Any, Callable, Iterable

from lifer.db import Database

# What a preview compares, by account kind. Views are compared as whole rows (they have no stable id).
BOOKS = {
    "journal": "SELECT j.date, j.account, a.name AS account_name, j.amount, j.memo, j.source FROM biz_journal j "
               "LEFT JOIN biz_accounts a ON a.code=j.account",
    "documents": "SELECT id, kind, status, number, date, due_date, total FROM biz_docs",
    "stock": "SELECT s.item_id, i.name, s.qty, s.value FROM biz_stock s JOIN biz_items i ON i.id=s.item_id",
    "payroll": "SELECT id, month, status, gross, net FROM biz_payroll_runs",
    "closing": "SELECT lock_date FROM biz_closings ORDER BY created_at DESC, id DESC LIMIT 1",
}
SCHEDULE = {
    "schedules": "SELECT start_date, end_date, note FROM schedule_plans",
    "slots": "SELECT p.start_date, s.weekday, s.start_min, s.end_min, s.label FROM schedule_slots s "
             "JOIN schedule_plans p ON p.id=s.plan_id",
}
TASKS = {"tasks": "SELECT id, parent_id, title, status, deleted FROM tasks"}
CREDITS = {"credits": "SELECT day, amount, reason FROM reward_ledger"}


def clone(db: Database) -> Database:
    """An in-memory copy of `db` that can't sync and is thrown away after use."""
    copy = Database(":memory:", db.kind)
    with db._lock:
        db.conn.backup(copy.conn)
    copy.conn.id_tables = db.conn.id_tables
    copy.conn.execute("UPDATE _sync_state SET enabled=0, applying=0 WHERE id=1")
    copy.conn.commit()
    return copy


def _snap(db: Database, watch: dict) -> dict[str, Counter]:
    out = {}
    for name, sql in watch.items():
        try:
            cur = db.conn.execute(sql)
        except sqlite3.Error:
            continue
        out[name + "#cols"] = [d[0] for d in cur.description]  # type: ignore[assignment]
        out[name] = Counter(tuple(r) for r in cur.fetchall())
    return out


def _diff(before: dict, after: dict, fmt: Callable[[str, dict], dict]) -> dict:
    changes = {}
    for name, now in after.items():
        if name.endswith("#cols"):
            continue
        cols = after[name + "#cols"]
        was = before.get(name, Counter())
        added = [fmt(name, dict(zip(cols, r))) for r in (now - was).elements()]
        removed = [fmt(name, dict(zip(cols, r))) for r in (was - now).elements()]
        if added or removed:
            changes[name] = {k: v for k, v in (("added", added), ("removed", removed)) if v}
    return changes


def preview(db: Database, fn: Callable[[Database], Any], watch: dict, fmt: Callable[[str, dict], dict] = lambda n, r: r
            ) -> tuple[Any, dict]:
    """(what fn returned on the copy, the rows it added or removed in the watched tables). Errors propagate."""
    copy = clone(db)
    try:
        before = _snap(copy, watch)
        result = fn(copy)
        return result, _diff(before, _snap(copy, watch), fmt)
    finally:
        copy.close()


def merge(*watches: Iterable[dict]) -> dict:
    out: dict = {}
    for w in watches:
        out.update(w)
    return out
