"""Accounts: any number of personal and business accounts on this device.

Every account is its own SQLite file, so accounts never mix data and each has its own settings, backups and
cloud database. `accounts.json` in the data folder lists them:

    <data folder>/accounts.json             the list and the account opened last
    <data folder>/lifer.db                  the first account ("main"): the data from before accounts existed
    <data folder>/accounts/<id>/lifer.db    every other account
    <data folder>/deleted/<id>-<time>/      files of removed accounts (kept, never reopened by the app)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import threading
import uuid
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from .db import BUSINESS, DB_NAME, KINDS, PERSONAL, Database, data_dir, default_db_path
from .i18n import _

REGISTRY = "accounts.json"
MAIN = "main"
COPIED_SETTINGS = ("theme", "device_lang")      # a new account starts with the look and language in use
NAME_SETTING = "device_account"                 # name and color, kept in the database to rebuild a lost list
_ID = re.compile(r"^[0-9a-z]{1,32}$")


@dataclass
class Account:
    id: str
    kind: str = PERSONAL
    name: str = ""
    color: int = 0

    @property
    def business(self) -> bool:
        return self.kind == BUSINESS


def _read_setting(path: Path, key: str) -> str:
    """One setting of a database that may be open elsewhere ('' when it cannot be read)."""
    if not path.exists():
        return ""
    try:
        with closing(sqlite3.connect(str(path), timeout=5)) as c:
            r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return r[0] if r else ""
    except sqlite3.Error:
        return ""


class AccountBook:
    """The accounts of this device. `write=False` (the reminder helper) never touches the list on disk."""

    def __init__(self, folder: Optional[Path] = None, write: bool = True):
        self.folder = Path(folder) if folder else data_dir()
        self.write = write
        self.accounts: list[Account] = []
        self.active_id = MAIN
        self._lock = threading.RLock()
        self.reload()

    # ---- the list on disk ---------------------------------------------------
    @property
    def file(self) -> Path:
        return self.folder / REGISTRY

    def reload(self) -> None:
        with self._lock:
            try:
                raw = json.loads(self.file.read_text(encoding="utf-8"))
                found = [Account(str(a["id"]), a["kind"], str(a.get("name", "")), int(a.get("color", 0)))
                         for a in raw["accounts"] if a["kind"] in KINDS and _ID.match(str(a["id"]))]
                active = str(raw.get("active", ""))
            except FileNotFoundError:
                found, active = self._rebuild(), MAIN
            except (OSError, ValueError, KeyError, TypeError):
                if self.write:  # unreadable: keep it aside, list the databases that exist
                    shutil.copy2(self.file, self.file.with_name(f"{REGISTRY}.bad"))
                found, active = self._rebuild(), MAIN
            self.accounts = found or [Account(MAIN)]
            self.active_id = active if self.get(active) else self.accounts[0].id
            if self.write and (not self.file.exists() or not found):
                self._save()

    def _rebuild(self) -> list[Account]:
        """The list, from the database files themselves."""
        out = []
        others = sorted((self.folder / "accounts").glob(f"*/{DB_NAME}"))
        if not others or self._main_path().exists():
            out.append(self._from_file(MAIN, self._main_path()))
        out += [self._from_file(p.parent.name, p) for p in others if _ID.match(p.parent.name)]
        return out

    @staticmethod
    def _from_file(aid: str, path: Path) -> Account:
        kind = _read_setting(path, "account_kind")
        try:
            saved = json.loads(_read_setting(path, NAME_SETTING) or "{}")
            name, color = str(saved.get("name", "")), int(saved.get("color", 0))
        except (ValueError, TypeError, AttributeError):
            name, color = "", 0
        return Account(aid, kind if kind in KINDS else PERSONAL, name or _read_setting(path, "user_name"), color)

    def _save(self) -> None:
        if not self.write:
            return
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"active": self.active_id, "accounts": [asdict(a) for a in self.accounts]},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.file)

    # ---- reading ------------------------------------------------------------
    def _main_path(self) -> Path:
        return default_db_path(self.folder)

    def path(self, aid: str) -> Path:
        return self._main_path() if aid == MAIN else self.folder / "accounts" / aid / DB_NAME

    def get(self, aid: str) -> Optional[Account]:
        return next((a for a in self.accounts if a.id == aid), None)

    @property
    def active(self) -> Account:
        return self.get(self.active_id) or self.accounts[0]

    def title(self, acc: Account) -> str:
        """The name shown for an account (the first one has no name until the user gives one)."""
        return acc.name or (_("My business") if acc.business else _("Personal"))

    def open(self, aid: str) -> Database:
        acc = self.get(aid)
        if acc is None:
            raise ValueError(_("This account no longer exists."))
        p = self.path(aid)
        p.parent.mkdir(parents=True, exist_ok=True)
        return Database(p, acc.kind)

    # ---- changing -----------------------------------------------------------
    def set_active(self, aid: str) -> None:
        with self._lock:
            if self.get(aid) is None:
                raise ValueError(_("This account no longer exists."))
            self.active_id = aid
            self._save()

    def _clean_name(self, name: str, skip: str = "") -> str:
        name = " ".join((name or "").split())
        if not name:
            raise ValueError(_("Give the account a name."))
        if any(self.title(a).casefold() == name.casefold() for a in self.accounts if a.id != skip):
            raise ValueError(_("Another account already has this name."))
        return name[:60]

    def create(self, kind: str, name: str, color: int = 0, like: Optional[Database] = None) -> Account:
        """A new, empty account. `like`: the open account whose theme and language it starts with."""
        if kind not in KINDS:
            raise ValueError(kind)
        with self._lock:
            acc = Account(uuid.uuid4().hex[:12], kind, self._clean_name(name), color)
            self.accounts.append(acc)
            try:
                db = self.open(acc.id)
                try:
                    for k in COPIED_SETTINGS if like else ():
                        db.set_setting(k, like.get_setting(k))
                    self._remember(db, acc)
                finally:
                    db.close()
                self._save()
            except Exception:
                self.accounts.remove(acc)
                raise
            return acc

    @staticmethod
    def _remember(db: Database, acc: Account) -> None:
        db.set_setting(NAME_SETTING, json.dumps({"name": acc.name, "color": acc.color}, ensure_ascii=False))

    def update(self, aid: str, name: str, color: int, db: Optional[Database] = None) -> Account:
        """Rename / recolor. `db`: the account's database when it is already open."""
        with self._lock:
            acc = self.get(aid)
            if acc is None:
                raise ValueError(_("This account no longer exists."))
            acc.name, acc.color = self._clean_name(name, aid), color
            self._save()
            target = db or self.open(aid)
            try:
                self._remember(target, acc)
            finally:
                if db is None:
                    target.close()
            return acc

    def remove(self, aid: str) -> Path:
        """Take an account off the list and move its files to `deleted/`. Its database must be closed, and it
        must not be the active account. Its cloud database, if any, is left alone."""
        with self._lock:
            acc = self.get(aid)
            if acc is None:
                raise ValueError(_("This account no longer exists."))
            if len(self.accounts) == 1:
                raise ValueError(_("The last account can't be removed."))
            if aid == self.active_id:
                raise ValueError(_("Switch to another account first."))
            src = self.path(aid)
            dst = self.folder / "deleted" / f"{aid}-{datetime.now():%Y%m%d-%H%M%S}"
            dst.mkdir(parents=True)
            moved: list[tuple[Path, Path]] = []
            try:
                # the database first: on Windows it cannot move while another program has it open
                for p in [src, *(src.with_name(src.name + s) for s in ("-wal", "-shm")), src.parent / "backups"]:
                    if p.exists():
                        p.rename(dst / p.name)
                        moved.append((dst / p.name, p))
            except OSError:
                for now, before in reversed(moved):
                    now.rename(before)
                dst.rmdir()
                raise ValueError(_("The account's files are in use. Close other Lifer windows and try again.")) \
                    from None
            if aid != MAIN:
                try:
                    src.parent.rmdir()  # only if nothing else is in it
                except OSError:
                    pass
            self.accounts.remove(acc)
            self._save()
            return dst

    def cloud_owner(self, url: str, skip: str) -> Optional[Account]:
        """The other account already synced with this cloud database, if any."""
        from .sync import normalize_url
        want = normalize_url(url).casefold()
        for a in self.accounts:
            if a.id != skip and _read_setting(self.path(a.id), "cloud_token") and \
                    normalize_url(_read_setting(self.path(a.id), "cloud_url")).casefold() == want:
                return a
        return None
