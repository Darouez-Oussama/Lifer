"""The accounts the server holds: one open Database and one CloudSync each, like a device that never closes.

The server is just another sync device: it gets its own id block and (business) its own number series, writes
through the same domain code and the same lock triggers, and its changes reach the phone and the PC through Turso."""
import threading
import time
import traceback
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Optional

from lifer import i18n
from lifer.accounts import Account, AccountBook
from lifer.db import BUSINESS, KINDS, PERSONAL, Database
from lifer.sync import CloudSync

KIND_WORD = {PERSONAL: "personal", BUSINESS: "business"}


class Hub:
    def __init__(self, folder: Path, *, sync: bool = True, turso=None):
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.sync = sync                    # False in tests that need no background threads
        self.turso = turso                  # turso_admin.Turso, or None
        self.book = AccountBook(folder)
        self.dbs: dict[str, Database] = {}
        self.clouds: dict[str, CloudSync] = {}
        self._done: dict[str, tuple] = {}   # account id -> (day, after noon) of the last housekeeping
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._ticker: Optional[threading.Thread] = None
        i18n.set_lang("en")                 # tool results are read by Claude, which answers in the user's language

    # ---- opening ------------------------------------------------------------
    def start(self) -> None:
        for acc in list(self.book.accounts):
            try:
                self._open(acc.id)
            except Exception:
                traceback.print_exc()
        self._ticker = threading.Thread(target=self._tick_loop, name="lifer-hub", daemon=True)
        self._ticker.start()

    def _open(self, aid: str) -> Database:
        with self._lock:
            if aid in self.dbs:
                return self.dbs[aid]
            db = self.book.open(aid)
            cs = CloudSync(db)
            cs.url_taken = lambda url, aid=aid: self._url_taken(url, aid)
            cs.on_first_sync = lambda aid=aid: self.housekeeping(aid, force=True)
            self.dbs[aid], self.clouds[aid] = db, cs
        if cs.configured and self.sync:
            cs.start()                      # housekeeping runs after the first sync (work from the phone counts)
        else:
            self.housekeeping(aid, force=True)
        return db

    def _url_taken(self, url: str, aid: str) -> Optional[str]:
        other = self.book.cloud_owner(url, skip=aid)
        return self.book.title(other) if other else None

    def close(self) -> None:
        self._stop.set()
        with self._lock:
            for aid in list(self.dbs):
                self._close(aid)

    def _close(self, aid: str) -> None:
        cs, db = self.clouds.pop(aid, None), self.dbs.pop(aid, None)
        if cs is not None:
            cs.retire(timeout=30)
        if db is not None:
            db.close()

    # ---- finding an account --------------------------------------------------
    def title(self, acc: Account) -> str:
        return self.book.title(acc)

    def find(self, ref: Optional[str], kind: Optional[str] = None) -> Account:
        """An account by id or name (case-insensitive). Left out: the only account (of `kind`)."""
        accounts = [a for a in self.book.accounts if kind is None or a.kind == kind]
        if ref:
            want = ref.strip().casefold()
            hit = next((a for a in self.book.accounts if a.id.casefold() == want or self.title(a).casefold() == want),
                       None)
            if hit is None:
                raise ValueError(f"No account named {ref!r}. Accounts: {self._names()}")
            if kind and hit.kind != kind:
                raise ValueError(f"{self.title(hit)!r} is a {KIND_WORD[hit.kind]} account; this tool needs a "
                                 f"{KIND_WORD[kind]} account. Accounts: {self._names()}")
            return hit
        if len(accounts) == 1:
            return accounts[0]
        if not accounts:
            raise ValueError(f"There is no {KIND_WORD.get(kind, '')} account yet. Create one with create_account."
                             .replace("  ", " "))
        raise ValueError(f"Say which account (parameter 'account'). Accounts: {self._names()}")

    def _names(self) -> str:
        return ", ".join(f"{self.title(a)} ({KIND_WORD[a.kind]}, id {a.id})" for a in self.book.accounts)

    def get(self, ref: Optional[str], kind: Optional[str] = None) -> tuple[Account, Database]:
        acc = self.find(ref, kind)
        return acc, self._open(acc.id)

    # ---- sync -----------------------------------------------------------------
    def fresh(self, aid: str, max_age: float = 30) -> bool:
        """Pull what other devices did a moment ago. True when this copy is known to be up to date (or has no cloud):
        only then may the server freeze today's plan."""
        cs = self.clouds.get(aid)
        if cs is None or not cs.configured:
            return True
        last = cs.last_sync()
        if cs.status in ("ok", "idle") and last and (datetime.now() - last).total_seconds() < max_age and not cs.pending():
            return True
        return cs.sync_once() if self.sync else False

    def changed(self, aid: str) -> None:
        """A tool wrote something: send it to the cloud soon."""
        cs = self.clouds.get(aid)
        if cs is not None and cs.configured and self.sync:
            cs.start()
            cs.kick()

    def cloud_info(self, aid: str) -> dict:
        cs = self.clouds.get(aid)
        if cs is None or not cs.configured:
            return {"cloud": "not connected"}
        last = cs.last_sync()
        return {"cloud": cs.status, "cloud_error": cs.error or None, "pending_changes": cs.pending(),
                "last_sync": last.isoformat(timespec="seconds") if last else None}

    # ---- the app's daily work, done here while the app is closed -------------------
    def housekeeping(self, aid: str, force: bool = False) -> None:
        now = datetime.now()
        key = (date.today(), now.hour >= 12)
        if not force and self._done.get(aid) == key:
            return
        self._done[aid] = key
        db = self.dbs.get(aid)
        if db is None:
            return
        from lifer import backup, coach, planner, tasks, tracking
        try:
            backup.auto_backup(db)
            if not db.business:
                tasks.migrate_subtask_modes(db)
                tracking.finalize_days(db)
                if self.fresh(aid, max_age=600):
                    planner.ensure_plan(db, date.today())
                coach.forget_old_orders(db)
            self.changed(aid)
        except Exception:
            traceback.print_exc()

    def _tick_loop(self) -> None:
        while not self._stop.wait(60):
            for aid in list(self.dbs):
                self.housekeeping(aid)
            on_tick = getattr(self, "on_tick", None)
            if on_tick:
                try:
                    on_tick()
                except Exception:
                    traceback.print_exc()

    # ---- accounts ------------------------------------------------------------------
    def info(self, acc: Account) -> dict:
        return {"id": acc.id, "name": self.title(acc), "kind": KIND_WORD[acc.kind], **self.cloud_info(acc.id)}

    def create(self, kind: str, name: str) -> Account:
        if kind not in KINDS:
            raise ValueError("kind must be 'personal' or 'business'")
        with self._lock:
            acc = self.book.create(kind, name)
            self._open(acc.id)
        return acc

    def rename(self, aid: str, name: str) -> Account:
        db = self._open(aid)
        acc = self.book.get(aid)
        acc = self.book.update(aid, name, acc.color if acc else 0, db)
        self.changed(aid)
        return acc

    def remove(self, aid: str) -> Path:
        """Take an account off this server (its cloud database and the other devices keep their data)."""
        with self._lock:
            if self.book.get(aid) is None:
                raise ValueError("This account no longer exists.")
            if len(self.book.accounts) == 1:
                raise ValueError("The last account can't be removed.")
            if self.book.active_id == aid:
                self.book.set_active(next(a.id for a in self.book.accounts if a.id != aid))
            self._close(aid)
            return self.book.remove(aid)

    def link(self, aid: str, url: str, token: str, mode: str = "auto") -> str:
        """Connect an account to a Turso database. mode: auto | download (the cloud replaces this copy) |
        upload (this copy replaces the cloud). Returns the mode used."""
        self._open(aid)
        cs = self.clouds[aid]
        if cs.configured:
            raise ValueError("This account is already connected to a cloud database.")
        info = cs.inspect(url, token)
        if mode == "auto":
            if info["remote_has_data"] and info["local_has_data"]:
                raise ValueError("Both this server's copy and the cloud database hold data. Choose which one to keep.")
            mode = "download" if info["remote_has_data"] else "upload"
        if mode not in ("download", "upload"):
            raise ValueError("mode must be auto, download or upload")
        cs.connect(url, token, mode)
        if not self.sync:
            cs.stop()
        self.housekeeping(aid, force=True)
        return mode

    def unlink(self, aid: str) -> None:
        cs = self.clouds.get(aid)
        if cs is not None:
            cs.stop()
            cs.disconnect(keep_url=False)


def wait_until(pred: Callable[[], bool], timeout: float = 10) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.05)
    return pred()
