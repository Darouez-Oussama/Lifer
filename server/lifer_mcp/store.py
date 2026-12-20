"""server.db: what the server itself keeps (never synced): OAuth clients, codes and tokens, web sessions, failed
logins and short-lived download links. Secrets are stored as SHA-256 hashes, so a copy of the file gives no access."""
import hashlib
import json
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (client_id TEXT PRIMARY KEY, info TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS pending (id TEXT PRIMARY KEY, data TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS codes (hash TEXT PRIMARY KEY, data TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, kind TEXT NOT NULL, client_id TEXT NOT NULL,
    scopes TEXT NOT NULL, resource TEXT, family TEXT NOT NULL, expires REAL NOT NULL);
CREATE INDEX IF NOT EXISTS tokens_family ON tokens(family);
CREATE TABLE IF NOT EXISTS sessions (hash TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS fails (at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS downloads (hash TEXT PRIMARY KEY, account TEXT NOT NULL, what TEXT NOT NULL,
    ref INTEGER NOT NULL, expires REAL NOT NULL);
"""

MAX_CLIENTS = 50


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def new_secret() -> str:
    return secrets.token_urlsafe(32)          # 256 bits


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, timeout=15)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    def _x(self, sql: str, args=()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    def _one(self, sql: str, args=()) -> Optional[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, args).fetchone()

    def sweep(self) -> None:
        now = time.time()
        with self._lock:
            for t in ("pending", "codes", "tokens", "sessions", "downloads"):
                self.conn.execute(f"DELETE FROM {t} WHERE expires<?", (now,))
            self.conn.execute("DELETE FROM fails WHERE at<?", (now - 86400,))
            self.conn.commit()

    # ---- OAuth clients ------------------------------------------------------
    def client(self, client_id: str) -> Optional[str]:
        r = self._one("SELECT info FROM clients WHERE client_id=?", (client_id,))
        return r["info"] if r else None

    def add_client(self, client_id: str, info: str) -> None:
        with self._lock:
            n = self.conn.execute("SELECT count(*) FROM clients").fetchone()[0]
            if n >= MAX_CLIENTS:   # registration is open (as claude.ai needs): keep a bound on what it stores
                self.conn.execute("DELETE FROM clients WHERE client_id IN (SELECT client_id FROM clients c WHERE NOT "
                                  "EXISTS (SELECT 1 FROM tokens t WHERE t.client_id=c.client_id) ORDER BY created "
                                  "LIMIT ?)", (n - MAX_CLIENTS + 1,))
            self.conn.execute("INSERT OR REPLACE INTO clients(client_id,info,created) VALUES(?,?,?)",
                              (client_id, info, time.time()))
            self.conn.commit()

    # ---- an authorization request waiting for the login page ---------------
    def add_pending(self, data: dict, ttl: int = 600) -> str:
        rid = new_secret()
        self._x("INSERT INTO pending(id,data,expires) VALUES(?,?,?)", (rid, json.dumps(data), time.time() + ttl))
        return rid

    def pending(self, rid: str) -> Optional[dict]:
        r = self._one("SELECT data FROM pending WHERE id=? AND expires>=?", (rid, time.time()))
        return json.loads(r["data"]) if r else None

    def drop_pending(self, rid: str) -> None:
        self._x("DELETE FROM pending WHERE id=?", (rid,))

    # ---- authorization codes ----------------------------------------------
    def add_code(self, code: str, data: dict, ttl: int = 300) -> None:
        self._x("INSERT INTO codes(hash,data,expires) VALUES(?,?,?)", (digest(code), json.dumps(data), time.time() + ttl))

    def code(self, code: str) -> Optional[dict]:
        r = self._one("SELECT data, expires FROM codes WHERE hash=?", (digest(code),))
        return {**json.loads(r["data"]), "expires_at": r["expires"]} if r else None

    def drop_code(self, code: str) -> bool:
        return self._x("DELETE FROM codes WHERE hash=?", (digest(code),)).rowcount == 1

    # ---- access and refresh tokens -----------------------------------------
    def add_token(self, token: str, kind: str, client_id: str, scopes: list[str], resource: Optional[str],
                  family: str, ttl: int) -> int:
        expires = int(time.time() + ttl)
        self._x("INSERT INTO tokens(hash,kind,client_id,scopes,resource,family,expires) VALUES(?,?,?,?,?,?,?)",
                (digest(token), kind, client_id, " ".join(scopes), resource, family, expires))
        return expires

    def token(self, token: str, kind: str) -> Optional[sqlite3.Row]:
        return self._one("SELECT * FROM tokens WHERE hash=? AND kind=? AND expires>=?", (digest(token), kind, time.time()))

    def drop_token(self, token: str) -> bool:
        return self._x("DELETE FROM tokens WHERE hash=?", (digest(token),)).rowcount == 1

    def drop_family(self, family: str) -> None:
        self._x("DELETE FROM tokens WHERE family=?", (family,))

    def drop_access(self, family: str) -> None:
        self._x("DELETE FROM tokens WHERE family=? AND kind='access'", (family,))

    def revoke_all(self) -> int:
        n = self._x("DELETE FROM tokens").rowcount
        self._x("DELETE FROM sessions")
        return n

    # ---- the owner's web session (cookie) ----------------------------------
    def add_session(self, ttl: int = 12 * 3600) -> tuple[str, str]:
        sid, csrf = new_secret(), new_secret()
        self._x("INSERT INTO sessions(hash,csrf,expires) VALUES(?,?,?)", (digest(sid), csrf, time.time() + ttl))
        return sid, csrf

    def session_csrf(self, sid: str) -> Optional[str]:
        r = self._one("SELECT csrf FROM sessions WHERE hash=? AND expires>=?", (digest(sid), time.time()))
        return r["csrf"] if r else None

    def drop_session(self, sid: str) -> None:
        self._x("DELETE FROM sessions WHERE hash=?", (digest(sid),))

    # ---- failed logins -------------------------------------------------------
    def add_fail(self) -> None:
        self._x("INSERT INTO fails(at) VALUES(?)", (time.time(),))

    def fails_since(self, seconds: float) -> int:
        return self._one("SELECT count(*) FROM fails WHERE at>=?", (time.time() - seconds,))[0]

    def clear_fails(self) -> None:
        self._x("DELETE FROM fails")

    # ---- download links (PDF documents and payslips) ------------------------
    def add_download(self, account: str, what: str, ref: int, ttl: int = 900) -> str:
        tok = new_secret()
        self._x("INSERT INTO downloads(hash,account,what,ref,expires) VALUES(?,?,?,?,?)",
                (digest(tok), account, what, ref, time.time() + ttl))
        return tok

    def download(self, tok: str) -> Optional[sqlite3.Row]:
        return self._one("SELECT * FROM downloads WHERE hash=? AND expires>=?", (digest(tok), time.time()))

    def close(self) -> None:
        with self._lock:
            self.conn.close()
