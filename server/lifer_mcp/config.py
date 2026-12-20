"""Settings of the server, read from the environment (or /etc/lifer-mcp.env through systemd)."""
import base64
import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ConfigError(Exception):
    pass


@dataclass
class Config:
    data: Path                 # folder of the accounts (accounts.json, lifer.db, accounts/<id>/lifer.db) and server.db
    public_url: str            # https://lifer.example.org (what claude.ai connects to), no trailing slash
    tz: str                    # the owner's time zone, e.g. Africa/Tunis: days, noon locks and plans follow it
    password_hash: str         # from `python -m lifer_mcp hash-password`
    turso_token: str = ""      # optional: Turso Platform API token, to create a cloud database for new accounts
    turso_org: str = ""
    turso_group: str = "default"
    host: str = "127.0.0.1"    # behind Caddy: listen on localhost only
    port: int = 8765

    @property
    def public_host(self) -> str:
        return urlparse(self.public_url).netloc

    @property
    def secure(self) -> bool:
        return self.public_url.startswith("https://")

    @classmethod
    def from_env(cls, env=None) -> "Config":
        env = os.environ if env is None else env
        missing = [k for k in ("LIFER_PUBLIC_URL", "LIFER_TZ", "LIFER_PASSWORD_HASH") if not env.get(k, "").strip()]
        if missing:
            raise ConfigError("Missing settings: " + ", ".join(missing) + " (see docs/MCP.md)")
        url = env["LIFER_PUBLIC_URL"].strip().rstrip("/")
        p = urlparse(url)
        if p.scheme not in ("http", "https") or not p.netloc or p.path not in ("", "/"):
            raise ConfigError("LIFER_PUBLIC_URL must look like https://lifer.example.org")
        if p.scheme == "http" and p.hostname not in ("localhost", "127.0.0.1"):
            raise ConfigError("LIFER_PUBLIC_URL must use https (claude.ai only connects over HTTPS)")
        tz = env["LIFER_TZ"].strip()
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError):
            raise ConfigError(f"Unknown time zone in LIFER_TZ: {tz!r} (example: Africa/Tunis)") from None
        if not env["LIFER_PASSWORD_HASH"].startswith("scrypt:"):
            raise ConfigError("LIFER_PASSWORD_HASH must come from `python -m lifer_mcp hash-password`")
        return cls(
            data=Path(env.get("LIFER_DATA") or Path.cwd() / "data-server").expanduser().resolve(),
            public_url=url, tz=tz, password_hash=env["LIFER_PASSWORD_HASH"].strip(),
            turso_token=env.get("TURSO_API_TOKEN", "").strip(), turso_org=env.get("TURSO_ORG", "").strip(),
            turso_group=env.get("TURSO_GROUP", "").strip() or "default",
            host=env.get("LIFER_HOST", "127.0.0.1"), port=int(env.get("LIFER_PORT", "8765")),
        )


def apply_timezone(tz: str) -> None:
    """Run the whole process in the owner's time zone: Python's date.today() and SQLite's 'localtime' (used by the
    lock triggers) both read TZ. Must happen before any database is opened."""
    os.environ["TZ"] = tz
    if hasattr(time, "tzset"):
        time.tzset()


# ---- the owner's password: scrypt, stored as scrypt:n:r:p:salt:hash (no '$': env files expand it) ----
_N, _R, _P = 2 ** 15, 8, 1


def hash_password(password: str) -> str:
    if len(password) < 10:
        raise ValueError("Use at least 10 characters.")
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=64 * 1024 * 1024)
    b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")  # noqa: E731
    return f"scrypt:{_N}:{_R}:{_P}:{b64(salt)}:{b64(h)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _s, n, r, p, salt, want = stored.split(":")
        unb64 = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))  # noqa: E731
        got = hashlib.scrypt(password.encode(), salt=unb64(salt), n=int(n), r=int(r), p=int(p),
                             maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(got, unb64(want))
    except (ValueError, TypeError):
        return False
