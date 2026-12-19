"""Cloud sync with your own Turso (libSQL) database.

Local-first: the app always reads and writes its local SQLite file, so it works
offline. When a cloud database is connected, triggers record every change in
`_sync_log`; a background thread pushes those rows to the cloud and pulls the
rows other devices changed (tracked in the cloud's `_changes` table).

The token is kept in this device's settings only and is never uploaded.
Talks to Turso's HTTP API (Hrana over HTTP, /v2/pipeline) with the standard
library only, so it runs unchanged on desktop and Android.
"""
from __future__ import annotations

import base64
import json
import re
import ssl
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from typing import Callable, Optional

from .i18n import _
from .db import KIND_SETTING, PERSONAL, Database, LOCAL_SETTING_SQL, is_local_setting, now_s

CHANGES_DDL = ("CREATE TABLE IF NOT EXISTS _changes (seq INTEGER PRIMARY KEY AUTOINCREMENT, tbl TEXT NOT NULL, "
               "pk TEXT NOT NULL, device TEXT NOT NULL, at TEXT NOT NULL DEFAULT (datetime('now')))")
PUSH_CHUNK = 300        # rows per cloud transaction
# A day's frozen plan (daily_plan_meta + its daily_plans rows) travels as one unit, so plans made on two
# devices for the same day are never merged into one. Its change-log entry: ("daily_plans_day", [day]).
PLAN_TABLES = ("daily_plan_meta", "daily_plans")
PLAN_DAY = "daily_plans_day"
PULL_PAGE = 1000        # change-log entries read per request
PUSH_EVERY = 15         # seconds between pushes while changes are waiting
CHECK_EVERY = 60        # seconds between checks for changes made on other devices


class CloudError(Exception):
    pass


class CloudOffline(CloudError):
    """The cloud could not be reached (no internet, timeout): changes wait and upload later."""


# ---------------------------------------------------------------- HTTP client
def normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    for prefix in ("libsql://", "wss://", "ws://"):
        if url.startswith(prefix):
            url = ("http://" if prefix == "ws://" else "https://") + url[len(prefix):]
    if url and not url.startswith(("https://", "http://")):
        url = "https://" + url
    return url


def _ssl_context() -> ssl.SSLContext:
    try:  # Android has no system CA bundle Python can read: use certifi's
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _arg(v) -> dict:
    if v is None:
        return {"type": "null"}
    if isinstance(v, bool):
        return {"type": "integer", "value": str(int(v))}
    if isinstance(v, int):
        return {"type": "integer", "value": str(v)}
    if isinstance(v, float):
        return {"type": "float", "value": v}
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"type": "blob", "base64": base64.b64encode(bytes(v)).decode().rstrip("=")}
    return {"type": "text", "value": str(v)}


def _val(cell: dict):
    t = cell.get("type")
    if t == "null":
        return None
    if t == "integer":
        return int(cell["value"])
    if t == "float":
        return float(cell["value"])
    if t == "blob":
        b = cell.get("base64", "")
        return base64.b64decode(b + "=" * (-len(b) % 4))
    return cell.get("value")


def _stmt(sql: str, args=()) -> dict:
    return {"sql": sql, "args": [_arg(a) for a in args]}


class Hrana:
    """Minimal client for the libSQL HTTP API."""

    def __init__(self, url: str, token: str, timeout: float = 25):
        self.base = normalize_url(url)
        self.token = (token or "").strip()
        self.timeout = timeout
        self._ctx = _ssl_context()

    def _post(self, requests: list[dict]) -> list[dict]:
        body = json.dumps({"requests": requests + [{"type": "close"}]}).encode()
        req = urllib.request.Request(self.base + "/v2/pipeline", data=body, method="POST", headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
            "User-Agent": "lifer-planner"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout,
                                        context=self._ctx if self.base.startswith("https") else None) as r:
                data = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise CloudError(_("The cloud refused the token. Create a new token and paste it again.")) from None
            if e.code == 404:
                raise CloudError(_("No database at this URL. Check the database URL.")) from None
            raise CloudError(_("Cloud error (HTTP {0}).", e.code)) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise CloudOffline(_("Can't reach the cloud. Check the internet connection.")) from e
        except ValueError:
            raise CloudError(_("The cloud sent an unreadable answer. Check the database URL.")) from None
        return data.get("results", [])[:len(requests)]

    @staticmethod
    def _rows(result: dict) -> list[list]:
        return [[_val(c) for c in row] for row in result.get("rows", [])]

    def run(self, stmts: list[tuple[str, list]]) -> list[list[list]]:
        """Execute statements in order (not atomic); returns the rows of each."""
        out = []
        for i in range(0, len(stmts), 200):
            part = stmts[i:i + 200]
            res = self._post([{"type": "execute", "stmt": _stmt(s, a)} for s, a in part])
            for r in res:
                if r.get("type") != "ok":
                    raise CloudError(_("Cloud query failed: ") + (r.get("error") or {}).get("message", "unknown error"))
                out.append(self._rows(r["response"]["result"]))
        return out

    def query(self, sql: str, args=()) -> list[list]:
        return self.run([(sql, list(args))])[0]

    def transaction(self, stmts: list[tuple[str, list]]) -> None:
        """All statements or none (BEGIN ... COMMIT inside one batch)."""
        steps = [{"stmt": _stmt("BEGIN")}]
        for s, a in stmts:
            steps.append({"stmt": _stmt(s, a), "condition": {"type": "ok", "step": len(steps) - 1}})
        commit = len(steps)
        steps.append({"stmt": _stmt("COMMIT"), "condition": {"type": "ok", "step": commit - 1}})
        steps.append({"stmt": _stmt("ROLLBACK"),
                      "condition": {"type": "not", "cond": {"type": "ok", "step": commit}}})
        res = self._post([{"type": "batch", "batch": {"steps": steps}}])[0]
        if res.get("type") != "ok":
            raise CloudError(_("Cloud write failed: ") + (res.get("error") or {}).get("message", "unknown error"))
        result = res["response"]["result"]
        errors = [e for e in result.get("step_errors", [])[:commit + 1] if e]
        if errors or result.get("step_results", [None] * (commit + 1))[commit] is None:
            msg = errors[0].get("message", "unknown error") if errors else "transaction not committed"
            raise CloudError(_("Cloud write failed: ") + msg)


# ---------------------------------------------------------------- sync engine
def _key(tbl: str, pk: str) -> tuple:
    try:
        return tbl, tuple(json.loads(pk))
    except ValueError:
        return tbl, (pk,)


class CloudSync:
    def __init__(self, db: Database):
        self.db = db
        self.status = "off"          # off | syncing | ok | offline | error
        self.error = ""
        self._remote_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._schema_ok = False
        self._listeners: list[Callable[[], None]] = []
        self.on_pulled: Optional[Callable[[int], None]] = None
        self.on_first_sync: Optional[Callable[[], None]] = None
        self._first = True
        self._retired = False
        self.url_taken: Optional[Callable[[str], Optional[str]]] = None   # name of the account using this URL
        if self.configured:
            self.status = "idle"
            db.ensure_id_block()  # devices connected before ids had ranges get theirs now

    # ---- configuration ----------------------------------------------------
    @property
    def url(self) -> str:
        return self.db.get_setting("cloud_url")

    @property
    def configured(self) -> bool:
        return bool(self.url and self.db.get_setting("cloud_token")
                    and self.db.scalar("SELECT enabled FROM _sync_state WHERE id=1") == 1)

    def _client(self) -> Hrana:
        return Hrana(self.url, self.db.get_setting("cloud_token"))

    @property
    def device(self) -> str:
        d = self.db.get_setting("cloud_device")
        if not d:
            d = uuid.uuid4().hex[:12]
            self.db.set_setting("cloud_device", d)
        return d

    def pending(self) -> int:
        return self.db.scalar("SELECT count(*) FROM (SELECT DISTINCT tbl, pk FROM _sync_log)", default=0)

    def last_sync(self) -> Optional[datetime]:
        v = self.db.get_setting("cloud_last_sync")
        return datetime.fromisoformat(v) if v else None

    def _set_status(self, status: str, error: str = "") -> None:
        self.status, self.error = status, error
        for fn in list(self._listeners):
            try:
                fn()
            except Exception:
                traceback.print_exc()

    def add_listener(self, fn: Callable[[], None]) -> None:
        self._listeners.append(fn)

    # ---- one cloud database per account, of the same kind -----------------
    def _check_owner(self, cl: Hrana) -> None:
        """Refuse a cloud database that belongs to another account. Runs before anything is written to it."""
        other = self.url_taken(cl.base) if self.url_taken else None
        if other:
            raise CloudError(_("The account “{0}” already uses this cloud database. Each account needs its own.", other))
        have = {r[0] for r in cl.query("SELECT name FROM sqlite_master WHERE type='table'")}
        if "settings" not in have:
            return
        r = cl.query("SELECT value FROM settings WHERE key=?", [KIND_SETTING])
        if r:
            kind = r[0][0]
        elif "_changes" in have and cl.query("SELECT 1 FROM _changes LIMIT 1"):
            kind = PERSONAL     # written by a version that had no accounts
        else:
            return              # prepared but never used
        if kind != self.db.kind:
            raise CloudError(_("This cloud database belongs to a business account. Use another one here.")
                             if kind != PERSONAL else
                             _("This cloud database belongs to a personal account. Use another one here."))

    # ---- cloud schema -----------------------------------------------------
    def _remote_ddl(self) -> list[tuple[str, list]]:
        out = []
        for t in self.db.synced_tables:
            sql = self.db.scalar("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,))
            sql = re.sub(r"^CREATE TABLE\s+(IF NOT EXISTS\s+)?", "CREATE TABLE IF NOT EXISTS ", sql)
            sql = re.sub(r"\s+REFERENCES\s+\w+\s*\(\s*\w+\s*\)", "", sql)
            out.append((sql, []))
        out.append((CHANGES_DDL, []))
        return out

    def _ensure_schema(self, cl: Hrana) -> None:
        if self._schema_ok:
            return
        cl.run(self._remote_ddl())
        # Add columns that newer app versions introduced.
        have = cl.run([(f"SELECT name FROM pragma_table_info('{t}')", []) for t in self.db.synced_tables])
        alters = []
        for t, rows in zip(self.db.synced_tables, have):
            remote = {r[0] for r in rows}
            for info in self.db.q(f"PRAGMA table_info({t})"):
                if info["name"] not in remote:
                    dflt = f" DEFAULT {info['dflt_value']}" if info["dflt_value"] is not None else ""
                    alters.append((f"ALTER TABLE {t} ADD COLUMN {info['name']} {info['type']}{dflt}", []))
        if alters:
            cl.run(alters)
        self._schema_ok = True

    # ---- connect / disconnect --------------------------------------------
    def local_has_data(self) -> bool:
        return any(self.db.scalar(f"SELECT 1 FROM {t} LIMIT 1") for t in self.db.content_tables)

    def inspect(self, url: str, token: str) -> dict:
        """Test the credentials and tell whether the cloud already holds data."""
        cl = Hrana(url, token)
        with self._remote_lock:
            self._schema_ok = False
            self._check_owner(cl)
            self._ensure_schema(cl)
            n = cl.query("SELECT (SELECT count(*) FROM _changes) + " +
                         " + ".join(f"(SELECT count(*) FROM {t})" for t in self.db.content_tables))[0][0]
        return {"remote_has_data": bool(n), "local_has_data": self.local_has_data()}

    def connect(self, url: str, token: str, mode: str) -> None:
        """mode: 'upload' (this device replaces the cloud) or 'download' (the cloud replaces this device)."""
        db = self.db
        db.set_setting("cloud_url", normalize_url(url))
        db.set_setting("cloud_token", token.strip())
        db.set_setting("cloud_version", 0)
        self.device  # noqa: B018  (creates the device id now)
        db.ensure_id_block()  # rows made on this device from now on get ids no other device uses
        db.x("UPDATE _sync_state SET enabled=1 WHERE id=1")
        self._schema_ok = False
        try:
            with self._remote_lock:
                cl = self._client()
                self._set_status("syncing")
                self._check_owner(cl)
                self._ensure_schema(cl)
                if mode == "download":
                    self._full_download(cl)
                else:
                    self._number_series()
                    self._full_upload(cl)
                while self._push(cl):
                    pass
                self._remember_tables()
                db.set_setting("cloud_last_sync", now_s())
            self._set_status("ok")
        except Exception:
            self.disconnect(keep_url=True)
            raise
        self.start()
        if mode == "download" and self.on_pulled:
            self.on_pulled(-1)

    def disconnect(self, keep_url: bool = True) -> None:
        db = self.db
        db.x("UPDATE _sync_state SET enabled=0 WHERE id=1")
        db.x("DELETE FROM _sync_log")
        for k in ("cloud_token", "cloud_version", "cloud_last_sync") + (() if keep_url else ("cloud_url",)):
            db.x("DELETE FROM settings WHERE key=?", (k,))
        self._schema_ok = False
        self._set_status("off")

    # ---- background worker -----------------------------------------------
    def start(self) -> None:
        if self._retired:
            return
        if self._thread and self._thread.is_alive():
            self._wake.set()
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="cloud-sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def retire(self, timeout: float = 60) -> bool:
        """The account is being closed: stop for good and wait for a running sync to end. Returns False when it
        is still busy (the database must then stay open)."""
        self._retired = True
        self.on_pulled = self.on_first_sync = None
        self._listeners.clear()
        self.stop()
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(timeout)
            if t.is_alive():
                return False
        if not self._remote_lock.acquire(timeout=timeout):
            return False
        self._remote_lock.release()
        return True

    def kick(self) -> None:
        """Sync soon (e.g. "Sync now")."""
        self._wake.set()

    def _loop(self) -> None:
        next_check = 0.0
        backoff = PUSH_EVERY
        while not self._stop.is_set():
            if self.configured and (self.pending() or time.monotonic() >= next_check or self._wake.is_set()):
                self._wake.clear()
                if self.sync_once():
                    next_check = time.monotonic() + CHECK_EVERY
                    backoff = PUSH_EVERY
                else:
                    next_check = time.monotonic() + backoff
                    backoff = min(backoff * 2, 300)
            elif not self.configured:
                self._set_status("off") if self.status != "off" else None
            if self._stop.is_set():
                return  # stop() came during the sync: its wake-up was already used above
            self._wake.wait(timeout=PUSH_EVERY if self.status != "offline" else backoff)

    def sync_once(self) -> bool:
        """Push local changes, then pull other devices' changes. Returns True on success."""
        if not self.configured:
            return False
        try:
            return self._sync_once()
        finally:
            if self._first:
                self._first = False
                if self.on_first_sync:
                    try:
                        self.on_first_sync()
                    except Exception:
                        traceback.print_exc()

    def _sync_once(self) -> bool:
        self._set_status("syncing")
        try:
            with self._remote_lock:
                cl = self._client()
                self._ensure_schema(cl)
                while self._push(cl):
                    pass
                pulled = self._fetch_new_tables(cl) + self._pull(cl)
                self.db.set_setting("cloud_last_sync", now_s())
            self._set_status("ok")
            if pulled and self.on_pulled:
                self.on_pulled(pulled)
            return True
        except CloudOffline as e:
            self._set_status("offline", str(e))
        except CloudError as e:
            self._set_status("error", str(e))
        except Exception as e:
            traceback.print_exc()
            self._set_status("error", f"Sync failed: {e}")
        return False

    # ---- push ------------------------------------------------------------
    def _push(self, cl: Hrana) -> int:
        db, dev = self.db, self.device
        rows = db.q("SELECT id, tbl, pk FROM _sync_log ORDER BY id LIMIT ?", (PUSH_CHUNK,))
        if not rows:
            return 0
        max_id = rows[-1]["id"]
        keys = list(dict.fromkeys((r["tbl"], r["pk"]) for r in rows))
        stmts = []
        plan_days: list[str] = []
        with db._lock:
            for t, pk in keys:
                if t not in self.db.synced_tables:
                    continue
                if t in PLAN_TABLES:
                    day = _key(t, pk)[1][0]
                    if day not in plan_days:
                        plan_days.append(day)
                    continue
                pkc, cols = db.pk_cols(t), db.cols(t)
                pkv = list(_key(t, pk)[1])
                where = " AND ".join(f"{c}=?" for c in pkc)
                row = db.one(f"SELECT {', '.join(cols)} FROM {t} WHERE {where}", pkv)
                if row is not None and not (t == "settings" and is_local_setting(row["key"])):
                    stmts.append((f"INSERT OR REPLACE INTO {t} ({', '.join(cols)}) VALUES "
                                  f"({', '.join('?' * len(cols))})", list(row)))
                else:
                    stmts.append((f"DELETE FROM {t} WHERE {where}", pkv))
                stmts.append(("INSERT INTO _changes (tbl, pk, device) VALUES (?, ?, ?)", [t, pk, dev]))
            for day in plan_days:
                stmts += self._plan_day_stmts(day)
        if stmts:
            cl.transaction(stmts)
        db.x("DELETE FROM _sync_log WHERE id <= ?", (max_id,))
        return len(keys)

    def _plan_day_stmts(self, day: str) -> list[tuple[str, list]]:
        """Replace one day's plan in the cloud with this device's (or remove it)."""
        db = self.db
        out: list[tuple[str, list]] = [("DELETE FROM daily_plans WHERE day=?", [day])]
        meta = db.one("SELECT day, capacity, generated_at FROM daily_plan_meta WHERE day=?", (day,))
        if meta is None:
            out.append(("DELETE FROM daily_plan_meta WHERE day=?", [day]))
        else:
            out.append(("INSERT OR REPLACE INTO daily_plan_meta (day, capacity, generated_at) VALUES (?, ?, ?)",
                        list(meta)))
            for r in db.q("SELECT day, task_id, minutes FROM daily_plans WHERE day=?", (day,)):
                out.append(("INSERT INTO daily_plans (day, task_id, minutes) VALUES (?, ?, ?)", list(r)))
        out.append(("INSERT INTO _changes (tbl, pk, device) VALUES (?, ?, ?)",
                    [PLAN_DAY, json.dumps([day]), self.device]))
        return out

    # ---- pull ------------------------------------------------------------
    def _apply(self, fn: Callable) -> None:
        """Write cloud data locally: lock triggers and change tracking step aside."""
        db = self.db
        with db._lock:
            c = db.conn
            c.commit()
            c.execute("PRAGMA foreign_keys = OFF")
            try:
                c.execute("BEGIN")
                c.execute("UPDATE _sync_state SET applying=1 WHERE id=1")
                fn(c)
                c.execute("UPDATE _sync_state SET applying=0 WHERE id=1")
                c.commit()
            except BaseException:
                c.rollback()
                raise
            finally:
                c.execute("PRAGMA foreign_keys = ON")

    def _pull(self, cl: Hrana) -> int:
        db, dev = self.db, self.device
        version = int(db.get_setting("cloud_version") or 0)
        total = 0
        while True:
            changes = cl.query("SELECT seq, tbl, pk, device FROM _changes WHERE seq > ? ORDER BY seq LIMIT ?",
                               [version, PULL_PAGE])
            if not changes:
                return total
            last: dict[tuple, str] = {}
            reset = False
            for seq, tbl, pk, by in changes:
                if tbl == "*":
                    reset = reset or by != dev
                    continue
                last[_key(tbl, pk)] = by
            if reset:  # another device replaced the whole cloud copy
                self._backup_before_reset()
                self._full_download(cl)
                return max(total, 1)
            new_version = changes[-1][0]
            pending = {_key(r["tbl"], r["pk"]) for r in db.q("SELECT DISTINCT tbl, pk FROM _sync_log")}
            pending_days = {pkv[0] for t, pkv in pending if t in PLAN_TABLES and pkv}
            days = [k[1][0] for k, by in last.items()
                    if k[0] == PLAN_DAY and by != dev and k[1] and k[1][0] not in pending_days]
            wanted = [k for k, by in last.items() if by != dev and k not in pending and k[0] in self.db.synced_tables
                      and not (k[0] in PLAN_TABLES and k[1] and k[1][0] in days)]
            stmts = []
            for t, pkv in wanted:
                where = " AND ".join(f"{c}=?" for c in db.pk_cols(t))
                stmts.append((f"SELECT {', '.join(db.cols(t))} FROM {t} WHERE {where}", list(pkv)))
            for day in days:
                stmts.append(("SELECT day, capacity, generated_at FROM daily_plan_meta WHERE day=?", [day]))
                stmts.append(("SELECT day, task_id, minutes FROM daily_plans WHERE day=?", [day]))
            fetched = cl.run(stmts) if stmts else []
            day_rows = fetched[len(wanted):]
            fetched = fetched[:len(wanted)]

            def write(c, wanted=wanted, fetched=fetched, new_version=new_version, days=days, day_rows=day_rows):
                for i, day in enumerate(days):  # a pulled day's plan replaces this device's plan of that day
                    meta, rows = day_rows[2 * i], day_rows[2 * i + 1]
                    c.execute("DELETE FROM daily_plans WHERE day=?", (day,))
                    c.execute("DELETE FROM daily_plan_meta WHERE day=?", (day,))
                    if meta:
                        c.execute("INSERT INTO daily_plan_meta (day, capacity, generated_at) VALUES (?, ?, ?)",
                                  meta[0])
                        c.executemany("INSERT INTO daily_plans (day, task_id, minutes) VALUES (?, ?, ?)", rows)
                for (t, pkv), rows in zip(wanted, fetched):
                    cols, pkc = db.cols(t), db.pk_cols(t)
                    if rows and not (t == "settings" and is_local_setting(rows[0][0])):
                        c.execute(f"INSERT OR REPLACE INTO {t} ({', '.join(cols)}) VALUES "
                                  f"({', '.join('?' * len(cols))})", rows[0])
                    elif not rows:
                        c.execute(f"DELETE FROM {t} WHERE {' AND '.join(f'{x}=?' for x in pkc)}", list(pkv))
                c.execute("INSERT INTO settings(key, value) VALUES('cloud_version', ?) "
                          "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(new_version),))

            self._apply(write)
            total += len(wanted) + len(days)
            version = new_version
            if len(changes) < PULL_PAGE:
                return total

    def _tables_now(self) -> dict[str, list[str]]:
        return {t: self.db.cols(t) for t in self.db.synced_tables}

    def _remember_tables(self) -> None:
        self.db.set_setting("cloud_tables", json.dumps(self._tables_now()))

    def _fetch_new_tables(self, cl: Hrana) -> int:
        """After an app update added tables or columns: download them in full, once. The older version skipped
        their changes while it moved `cloud_version` past them, so the change log alone would never bring them."""
        db = self.db
        now = self._tables_now()
        try:
            known = json.loads(db.get_setting("cloud_tables") or "null")
        except ValueError:
            known = None
        if known == now:
            return 0
        fresh = [t for t, cols in now.items() if known is not None and set(cols) - set(known.get(t, []))]
        total = 0
        if fresh:
            data = cl.run([(f"SELECT {', '.join(now[t])} FROM {t}", []) for t in fresh])

            def write(c):
                nonlocal total
                waiting = {_key(r["tbl"], r["pk"]) for r in c.execute("SELECT DISTINCT tbl, pk FROM _sync_log")}
                for t, rows in zip(fresh, data):
                    at = [now[t].index(k) for k in db.pk_cols(t)]
                    rows = [r for r in rows if (t, tuple(r[i] for i in at)) not in waiting
                            and not (t == "settings" and is_local_setting(r[0]))]
                    c.executemany(f"INSERT OR REPLACE INTO {t} ({', '.join(now[t])}) VALUES "
                                  f"({', '.join('?' * len(now[t]))})", rows)
                    total += len(rows)
            self._apply(write)
        self._remember_tables()
        return total

    def _backup_before_reset(self) -> None:
        """Keep a copy of this device's data (and its unsent changes) before the cloud copy replaces it."""
        if self.db.path == ":memory:":
            return
        from .backup import backup_dir
        dst = backup_dir(self.db) / f"before-cloud-reset-{datetime.now():%Y%m%d-%H%M%S}.db"
        self.db.backup_to(dst)

    # ---- whole-database transfers ------------------------------------------
    def _full_download(self, cl: Hrana) -> None:
        db = self.db
        version = cl.query("SELECT coalesce(max(seq), 0) FROM _changes")[0][0]
        cols = {t: db.cols(t) for t in self.db.synced_tables}
        data = cl.run([(f"SELECT {', '.join(cols[t])} FROM {t}", []) for t in self.db.synced_tables])

        def write(c):
            for t in reversed(self.db.synced_tables):
                if t == "settings":
                    c.execute("DELETE FROM settings WHERE NOT " + LOCAL_SETTING_SQL.format(k="key"))
                else:
                    c.execute(f"DELETE FROM {t}")
            for t, rows in zip(self.db.synced_tables, data):
                if t == "settings":
                    rows = [r for r in rows if not is_local_setting(r[0])]
                c.executemany(f"INSERT OR REPLACE INTO {t} ({', '.join(cols[t])}) VALUES "
                              f"({', '.join('?' * len(cols[t]))})", rows)
            c.execute("DELETE FROM _sync_log")
            c.execute("INSERT INTO settings(key, value) VALUES('cloud_version', ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(version),))

        self._apply(write)
        self._number_series()

    def _number_series(self) -> None:
        """Business accounts: documents issued on this device get numbers no other device gives."""
        if self.db.business:
            from .business.docs import ensure_series
            ensure_series(self.db)

    def _full_upload(self, cl: Hrana) -> None:
        db = self.db
        stmts = [(f"DELETE FROM {t}", []) for t in self.db.synced_tables]
        stmts.append(("INSERT INTO _changes (tbl, pk, device) VALUES ('*', '[]', ?)", [self.device]))
        cl.transaction(stmts)
        version = cl.query("SELECT coalesce(max(seq), 0) FROM _changes")[0][0]
        with db.tx() as c:
            c.execute("DELETE FROM _sync_log")
            for t in self.db.synced_tables:
                pk = "json_array(" + ", ".join(db.pk_cols(t)) + ")"
                where = " WHERE NOT " + LOCAL_SETTING_SQL.format(k="key") if t == "settings" else ""
                c.execute(f"INSERT INTO _sync_log (tbl, pk) SELECT '{t}', {pk} FROM {t}{where}")
            c.execute("INSERT INTO settings(key, value) VALUES('cloud_version', ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(version),))
