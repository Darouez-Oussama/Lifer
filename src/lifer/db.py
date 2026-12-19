"""SQLite storage for Lifer.

One connection guarded by a lock (Flet runs handlers on worker threads).
Immutability rules (locked work schedules, past work logs) are enforced by
SQLite triggers, so no UI bug can break them.
"""
from __future__ import annotations

import os
import random
import re
import sqlite3
import sys
import threading
from datetime import date, datetime
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tasks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id     INTEGER REFERENCES tasks(id),
    title         TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    color         INTEGER NOT NULL DEFAULT 0,
    priority      INTEGER NOT NULL DEFAULT 2,      -- 0 urgent .. 3 low
    est_minutes   INTEGER NOT NULL DEFAULT 60,     -- leaves only; parents = sum of children
    start_date    TEXT,
    due_date      TEXT,
    manual_dates  INTEGER NOT NULL DEFAULT 0,      -- 1 = user fixed the dates, 0 = auto computed
    mode          TEXT NOT NULL DEFAULT 'seq',     -- children layout: seq | par
    status        TEXT NOT NULL DEFAULT 'todo',    -- todo | doing | done
    completed_at  TEXT,
    position      INTEGER NOT NULL DEFAULT 0,
    deleted       INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_tasks_parent ON tasks(parent_id);

-- Planned work schedule: a period (>= 7 days) with weekly time slots. Locked once created.
CREATE TABLE IF NOT EXISTS schedule_plans (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    start_date  TEXT NOT NULL,
    end_date    TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS schedule_slots (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id    INTEGER NOT NULL REFERENCES schedule_plans(id),
    weekday    INTEGER NOT NULL,          -- 0 = Monday
    start_min  INTEGER NOT NULL,          -- minutes from midnight
    end_min    INTEGER NOT NULL,
    label      TEXT NOT NULL DEFAULT ''
);

-- Actual attendance: check-in / check-out.
CREATE TABLE IF NOT EXISTS work_sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    day         TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    ended_at    TEXT,
    auto_closed INTEGER NOT NULL DEFAULT 0
);

-- Time spent on a task.
CREATE TABLE IF NOT EXISTS work_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL REFERENCES tasks(id),
    day         TEXT NOT NULL,
    minutes     INTEGER NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_logs_day ON work_logs(day);
CREATE INDEX IF NOT EXISTS ix_logs_task ON work_logs(task_id);

-- Frozen plan of the day.
CREATE TABLE IF NOT EXISTS daily_plan_meta (
    day           TEXT PRIMARY KEY,
    capacity      INTEGER NOT NULL,
    generated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_plans (
    day      TEXT NOT NULL,
    task_id  INTEGER NOT NULL,
    minutes  INTEGER NOT NULL,
    PRIMARY KEY (day, task_id)
);

CREATE TABLE IF NOT EXISTS daily_reports (
    day           TEXT PRIMARY KEY,
    score         INTEGER NOT NULL,
    planned       INTEGER NOT NULL,
    worked        INTEGER NOT NULL,
    data          TEXT NOT NULL,
    finalized_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reward_ledger (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    day         TEXT NOT NULL,
    amount      INTEGER NOT NULL,
    reason      TEXT NOT NULL,
    key         TEXT UNIQUE,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS reward_catalog (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    title   TEXT NOT NULL,
    icon    TEXT NOT NULL DEFAULT 'REDEEM_ROUNDED',
    cost    INTEGER NOT NULL,
    active  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- Days off that are not scored (sick, holiday, exam...). Limited per month.
CREATE TABLE IF NOT EXISTS exception_days (
    day         TEXT PRIMARY KEY,
    kind        TEXT NOT NULL DEFAULT 'other',
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Habits / recurring tasks: per_week = 7 means every day.
CREATE TABLE IF NOT EXISTS habits (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    icon        TEXT NOT NULL DEFAULT 'REPEAT_ROUNDED',
    color       INTEGER NOT NULL DEFAULT 0,
    per_week    INTEGER NOT NULL DEFAULT 7,
    active      INTEGER NOT NULL DEFAULT 1,
    position    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS habit_checks (
    habit_id  INTEGER NOT NULL,
    day       TEXT NOT NULL,
    PRIMARY KEY (habit_id, day)
);

-- Quick capture: ideas to sort into goals later.
CREATE TABLE IF NOT EXISTS inbox (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Notes and links attached to a task.
CREATE TABLE IF NOT EXISTS task_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL,
    text        TEXT NOT NULL DEFAULT '',
    url         TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_notes_task ON task_notes(task_id);

-- History of deadline extensions (so moving deadlines stays honest).
CREATE TABLE IF NOT EXISTS deadline_changes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL,
    old_due     TEXT,
    new_due     TEXT NOT NULL,
    reason      TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ---------- cloud sync bookkeeping (local only) ----------
CREATE TABLE IF NOT EXISTS _sync_state (
    id        INTEGER PRIMARY KEY CHECK (id = 1),
    enabled   INTEGER NOT NULL DEFAULT 0,      -- 1 = record changes for the cloud
    applying  INTEGER NOT NULL DEFAULT 0       -- 1 = writing data pulled from the cloud
);
INSERT OR IGNORE INTO _sync_state(id, enabled, applying) VALUES (1, 0, 0);
CREATE TABLE IF NOT EXISTS _sync_log (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    tbl  TEXT NOT NULL,
    pk   TEXT NOT NULL                          -- JSON array of primary-key values
);
"""

# Immutability rules. They step aside only while cloud sync writes data that was
# already accepted on another device (_sync_state.applying = 1).
_NOT_SYNCING = "(SELECT applying FROM _sync_state WHERE id = 1) = 0"
# A schedule stays editable until the day it starts; from then on it is locked.
_STARTED = "{0} <= date('now','localtime')"
_PLAN_STARTED = _STARTED.format("OLD.start_date")
_SLOT_STARTED = _STARTED.format("(SELECT start_date FROM schedule_plans WHERE id = OLD.plan_id)")
# Yesterday's work can still be logged until noon (the first day that is still open).
LOG_OPEN_DAY = ("(CASE WHEN time('now','localtime') < '12:00:00' THEN date('now','localtime','-1 day') "
                "ELSE date('now','localtime') END)")
LOCK_TRIGGERS = {
    "lock_plan_update": f"BEFORE UPDATE ON schedule_plans WHEN ({_PLAN_STARTED} OR NEW.start_date < date('now','localtime')) "
                        f"AND {_NOT_SYNCING} "
                        "BEGIN SELECT RAISE(ABORT, 'Work schedules are locked and cannot be modified'); END",
    "lock_plan_delete": f"BEFORE DELETE ON schedule_plans WHEN {_PLAN_STARTED} AND {_NOT_SYNCING} "
                        "BEGIN SELECT RAISE(ABORT, 'Work schedules are locked and cannot be deleted'); END",
    "lock_slot_update": f"BEFORE UPDATE ON schedule_slots WHEN {_SLOT_STARTED} AND {_NOT_SYNCING} "
                        "BEGIN SELECT RAISE(ABORT, 'Work schedules are locked and cannot be modified'); END",
    "lock_slot_delete": f"BEFORE DELETE ON schedule_slots WHEN {_SLOT_STARTED} AND {_NOT_SYNCING} "
                        "BEGIN SELECT RAISE(ABORT, 'Work schedules are locked and cannot be deleted'); END",
    "lock_past_logs_update": f"BEFORE UPDATE ON work_logs WHEN OLD.day < {LOG_OPEN_DAY} AND {_NOT_SYNCING} "
                             "BEGIN SELECT RAISE(ABORT, 'Logs of past days are locked'); END",
    "lock_past_logs_delete": f"BEFORE DELETE ON work_logs WHEN OLD.day < {LOG_OPEN_DAY} AND {_NOT_SYNCING} "
                             "BEGIN SELECT RAISE(ABORT, 'Logs of past days are locked'); END",
    "lock_past_sessions_delete": f"BEFORE DELETE ON work_sessions WHEN OLD.day < date('now','localtime') "
                                 f"AND {_NOT_SYNCING} BEGIN SELECT RAISE(ABORT, 'Sessions of past days are locked'); END",
}

# Tables mirrored to the cloud (order matters for a full download: parents first).
SYNCED_TABLES = ["settings", "reward_catalog", "tasks", "schedule_plans", "schedule_slots", "work_sessions",
                 "work_logs", "daily_plan_meta", "daily_plans", "daily_reports", "reward_ledger",
                 "exception_days", "habits", "habit_checks", "inbox", "task_notes", "deadline_changes"]
# Columns added after the first release: (table, column, declaration).
ADDED_COLUMNS = [("work_sessions", "energy", "INTEGER")]
# Settings that belong to one device and never leave it (the cloud token above all).
LOCAL_SETTING_SQL = ("({k} LIKE 'cloud\\_%' ESCAPE '\\' OR {k} LIKE 'notif\\_%' ESCAPE '\\' "
                     "OR {k} LIKE 'device\\_%' ESCAPE '\\' OR {k} IN ('theme', 'onboarded'))")
PERSONAL, BUSINESS = "personal", "business"
KINDS = (PERSONAL, BUSINESS)
KIND_SETTING = "account_kind"      # synced, so a cloud database is never connected to the wrong kind of account
LOCAL_PREFIXES = ("cloud_", "notif_", "device_")


def is_local_setting(key: str) -> bool:
    return key.startswith(LOCAL_PREFIXES) or key in ("theme", "onboarded")


DEFAULT_SETTINGS = {
    "theme": "dark",
    "default_capacity": "240",      # minutes/day used when no schedule is locked
    "user_name": "",
    "onboarded": "0",
}

from .i18n import N_  # noqa: E402  (default reward names follow the language where shown)

DEFAULT_REWARDS = [
    (N_("Gaming session (1h)"), "SPORTS_ESPORTS_ROUNDED", 60),
    (N_("Watch a movie"), "MOVIE_ROUNDED", 120),
    (N_("One series episode"), "LIVE_TV_ROUNDED", 45),
    (N_("Favourite treat / meal"), "LOCAL_PIZZA_ROUNDED", 90),
    (N_("Lazy morning"), "BEDTIME_ROUNDED", 150),
    (N_("Full day off"), "BEACH_ACCESS_ROUNDED", 480),
]


APP_NAME = "Lifer"
DB_NAME = "lifer.db"
OLD_DB_NAME = "momentum.db"  # name of the database file before the app was renamed to Lifer


def _user_data_base() -> Path:
    if sys.platform.startswith("win"):
        return Path(os.getenv("APPDATA") or Path.home())
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def default_db_path(folder: Path | None = None) -> Path:
    """`<data folder>/lifer.db`. A database still named `momentum.db` there is renamed once
    (with its -wal/-shm files), so no data is left behind. If it cannot be renamed (another process
    holds it open on Windows), the old file keeps being used until a later start."""
    folder = folder or data_dir()
    new, old = folder / DB_NAME, folder / OLD_DB_NAME
    if new.exists() or not old.exists():
        return new
    try:
        old.rename(new)
    except OSError:
        return old
    for suffix in ("-wal", "-shm"):
        side = old.with_name(old.name + suffix)
        if side.exists():
            side.rename(new.with_name(new.name + suffix))
    return new


def data_dir() -> Path:
    env = os.getenv("LIFER_DATA") or os.getenv("FLET_APP_STORAGE_DATA")
    if env:
        p = Path(env)
    elif getattr(sys, "frozen", False):  # packaged desktop app: per-user data folder
        p = _user_data_base() / APP_NAME
    else:
        p = Path(__file__).resolve().parents[2] / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


# ---- row ids that never collide between synced devices ----------------------
# With cloud sync on, each device takes new ids from its own range: block << ID_BITS onwards, where
# `cloud_block` is a random number picked once per device. Rows created on two devices while offline
# therefore never share an id (with plain AUTOINCREMENT both would take max(id) + 1 and one would
# overwrite the other in the cloud). Ids below 1 << ID_BITS are the ones made before sync was on.
ID_BITS = 40
ID_BLOCKS = 1 << 22                # block < 2**22, so ids stay below 2**62
BLOCK_SETTING = "cloud_block"      # a local setting: never synced, kept on disconnect
_INSERT = re.compile(r"^\s*INSERT\s+(OR\s+\w+\s+)?INTO\s+(\w+)\s*\(([^)]*)\)\s*VALUES\s*\((.*)\)\s*;?\s*$",
                     re.S | re.I)


class _Conn(sqlite3.Connection):
    """A connection that gives rows inserted into a synced table an id from this device's range,
    whenever the INSERT does not name one itself (sync writes always do)."""
    id_tables: frozenset = frozenset()

    def _base(self) -> int:
        ex = super().execute
        r = ex("SELECT enabled FROM _sync_state WHERE id=1").fetchone()
        if not r or r[0] != 1:
            return 0
        b = ex("SELECT value FROM settings WHERE key=?", (BLOCK_SETTING,)).fetchone()
        try:
            block = int(b[0]) if b else 0
        except ValueError:
            block = 0
        return block << ID_BITS if 0 < block < ID_BLOCKS else 0

    def _rewrite(self, sql: str):
        """(new sql, table, base) when this INSERT needs an id from our range, else None."""
        if not self.id_tables or "INSERT" not in sql[:40].upper():
            return None
        m = _INSERT.match(sql)
        if not m or m.group(2) not in self.id_tables or "),(" in m.group(4).replace(" ", ""):
            return None
        if "id" in (c.strip().lower() for c in m.group(3).split(",")):
            return None
        base = self._base()
        if not base:
            return None
        verb = f"INSERT {m.group(1) or ''}INTO {m.group(2)}"
        return f"{verb}(id, {m.group(3)}) VALUES(?, {m.group(4)})", m.group(2), base

    def _next_id(self, table: str, base: int) -> int:
        r = super().execute(f"SELECT max(id) FROM {table} WHERE id > ? AND id < ?",
                            (base, base + (1 << ID_BITS))).fetchone()
        return (r[0] or base) + 1

    def execute(self, sql, params=()):
        rw = self._rewrite(sql) if isinstance(params, (tuple, list)) else None
        if rw:
            sql, table, base = rw
            params = (self._next_id(table, base), *params)
        return super().execute(sql, params)

    def executemany(self, sql, seq):
        rw = self._rewrite(sql)
        if not rw:
            return super().executemany(sql, seq)
        sql, table, base = rw
        cur = None
        for params in seq:  # one by one: each row needs the next id
            cur = super().execute(sql, (self._next_id(table, base), *params))
        return cur if cur is not None else self.cursor()


class Database:
    def __init__(self, path: str | Path | None = None, kind: str | None = None):
        """`kind`: "personal" or "business". Left out, an existing file keeps the kind it was made with."""
        self.path = str(path or default_db_path())
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15, factory=_Conn)
        self.conn.row_factory = sqlite3.Row
        if self.path != ":memory:":
            # lets the desktop notification helper read while the app writes
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.closed = False
        with self._lock:
            self.conn.executescript(SCHEMA)
            self.kind = kind or self.scalar("SELECT value FROM settings WHERE key=?", (KIND_SETTING,), PERSONAL)
            self.synced_tables = list(SYNCED_TABLES)
            self.content_tables = ("tasks", "schedule_plans", "work_sessions", "work_logs")
            if self.business:
                from .business import schema as biz
                self.conn.executescript(biz.SCHEMA)
                self.synced_tables += biz.TABLES
                self.content_tables = biz.CONTENT_TABLES
                biz.install_views(self.conn)
            self._add_columns()
            self._install_triggers()
            self._seed()
            self.conn.id_tables = frozenset(
                t for t in self.synced_tables
                if "AUTOINCREMENT" in (self.scalar("SELECT sql FROM sqlite_master WHERE name=?", (t,)) or "").upper())

    @property
    def business(self) -> bool:
        return self.kind == BUSINESS

    def close(self) -> None:
        with self._lock:
            if not self.closed:
                self.closed = True
                self.conn.close()

    def ensure_id_block(self) -> int:
        """This device's id range for cloud sync (picked once at random, then kept for good)."""
        v = self.get_setting(BLOCK_SETTING)
        if v.isdigit() and 0 < int(v) < ID_BLOCKS:
            return int(v)
        block = random.SystemRandom().randrange(1, ID_BLOCKS)
        self.set_setting(BLOCK_SETTING, block)
        return block

    # ---- primitives -------------------------------------------------------
    def q(self, sql: str, params: tuple | list = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | list = ()):
        with self._lock:
            return self.conn.execute(sql, params).fetchone()

    def scalar(self, sql: str, params: tuple | list = (), default=None):
        r = self.one(sql, params)
        return default if r is None or r[0] is None else r[0]

    def x(self, sql: str, params: tuple | list = ()) -> int:
        with self._lock:
            try:
                cur = self.conn.execute(sql, params)
            except sqlite3.Error:
                # a refused write (e.g. a lock trigger) must not leave a transaction open
                self.conn.rollback()
                raise
            self.conn.commit()
            return cur.lastrowid

    def many(self, sql: str, rows: list) -> None:
        with self._lock:
            try:
                self.conn.executemany(sql, rows)
            except sqlite3.Error:
                self.conn.rollback()
                raise
            self.conn.commit()

    def tx(self):
        """`with db.tx(): ...` - atomic block."""
        db = self

        class _Tx:
            def __enter__(self_):
                db._lock.acquire()
                db.conn.execute("BEGIN")
                return db.conn

            def __exit__(self_, exc_type, exc, tb):
                try:
                    if exc_type:
                        db.conn.rollback()
                    else:
                        db.conn.commit()
                finally:
                    db._lock.release()
                return False

        return _Tx()

    def pk_cols(self, table: str) -> list[str]:
        info = self.conn.execute(f"PRAGMA table_info({table})").fetchall()
        return [r["name"] for r in sorted((r for r in info if r["pk"]), key=lambda r: r["pk"])]

    def cols(self, table: str) -> list[str]:
        return [r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})").fetchall()]

    def _add_columns(self) -> None:
        added = list(ADDED_COLUMNS)
        if self.business:
            from .business.schema import ADDED_COLUMNS as biz_added
            added += biz_added
        for table, col, decl in added:
            if col not in self.cols(table):
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        self.conn.commit()

    def _install_triggers(self) -> None:
        """(Re)create the lock triggers and the change-tracking triggers used by cloud sync."""
        c = self.conn
        have = {r[0]: r[1] for r in c.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'")}

        def install(name: str, sql: str) -> None:
            if have.get(name) != sql:
                c.execute(f"DROP TRIGGER IF EXISTS {name}")
                c.execute(sql)
        locks = dict(LOCK_TRIGGERS)
        if self.business:
            from .business.schema import lock_triggers
            locks.update(lock_triggers(_NOT_SYNCING))
        for name, body in locks.items():
            install(name, f"CREATE TRIGGER {name} {body}")
        track = "(SELECT enabled = 1 AND applying = 0 FROM _sync_state WHERE id = 1)"
        for t in self.synced_tables:
            pks = self.pk_cols(t)
            for ev, ref in (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD")):
                name = f"_sync_{t}_{ev.lower()}"
                cond = track
                if t == "settings":
                    cond += " AND NOT " + LOCAL_SETTING_SQL.format(k=f"{ref}.key")
                pk_json = "json_array(" + ", ".join(f"{ref}.{p}" for p in pks) + ")"
                install(name, f"CREATE TRIGGER {name} AFTER {ev} ON {t} WHEN {cond} "
                              f"BEGIN INSERT INTO _sync_log(tbl, pk) VALUES ('{t}', {pk_json}); END")
        c.commit()

    def backup_to(self, dst: str | Path, keep_secrets: bool = False) -> None:
        """Consistent copy of the live database (safe with WAL and concurrent writers).

        The cloud token is left out: backups get copied around (USB sticks, mail) and the token gives
        full access to the cloud database. After restoring one, paste the token again in Settings."""
        with self._lock:
            self.conn.commit()
            out = sqlite3.connect(str(dst))
            try:
                self.conn.backup(out)
                if not keep_secrets:
                    out.execute("DELETE FROM settings WHERE key IN ('cloud_token')")
                    out.commit()
            finally:
                out.close()

    # ---- settings ---------------------------------------------------------
    def get_setting(self, key: str) -> str:
        v = self.scalar("SELECT value FROM settings WHERE key=?", (key,))
        return v if v is not None else DEFAULT_SETTINGS.get(key, "")

    def set_setting(self, key: str, value) -> None:
        self.x("INSERT INTO settings(key,value) VALUES(?,?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def _seed(self) -> None:
        for k, v in DEFAULT_SETTINGS.items():
            self.conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        self.conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (KIND_SETTING, self.kind))
        if self.business:
            from .business.core import seed
            seed(self.conn)
        if not self.conn.execute("SELECT 1 FROM reward_catalog LIMIT 1").fetchone():
            self.conn.executemany("INSERT INTO reward_catalog(title,icon,cost) VALUES(?,?,?)", DEFAULT_REWARDS)
        self.conn.commit()


# ---- date helpers ----------------------------------------------------------
def d2s(d: date) -> str:
    return d.isoformat()


def s2d(s: str | None) -> date | None:
    if not s:
        return None
    return date.fromisoformat(s[:10])


def now_s() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def today() -> date:
    return date.today()
