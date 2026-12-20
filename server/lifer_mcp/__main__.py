"""python -m lifer_mcp [serve | hash-password | revoke-all]

    serve           run the server (settings from the environment, see docs/MCP.md)
    hash-password   ask for a password and print the LIFER_PASSWORD_HASH line for the env file
    revoke-all      sign every client out (Claude must connect again) and close every web session
"""
import getpass
import os
import sys
from pathlib import Path


def serve() -> None:
    from .config import Config, ConfigError, apply_timezone
    try:
        cfg = Config.from_env()
    except ConfigError as exc:
        sys.exit(f"lifer-mcp: {exc}")
    apply_timezone(cfg.tz)          # before any database is opened: days and noon locks follow the owner's zone

    import uvicorn

    from .app import build_mcp, transport_security
    from .auth import Gate, LiferOAuthProvider
    from .common import Ctx
    from .hub import Hub
    from .store import Store
    from .turso_admin import Turso
    from . import web

    cfg.data.mkdir(parents=True, exist_ok=True)
    store = Store(cfg.data / "server.db")
    turso = Turso(cfg.turso_token, cfg.turso_org, cfg.turso_group) if cfg.turso_token and cfg.turso_org else None
    hub = Hub(cfg.data, turso=turso)
    hub.on_tick = store.sweep
    hub.start()
    provider = LiferOAuthProvider(cfg, store)
    server = build_mcp(Ctx(hub, cfg.public_url, store), provider, cfg.public_url)
    web.setup(server, cfg, store, hub, provider, Gate(cfg, store))
    app = server.streamable_http_app(streamable_http_path="/mcp", transport_security=transport_security(cfg.public_host),
                                     host=cfg.host)
    print(f"Lifer MCP server: {cfg.public_url}/mcp  (listening on {cfg.host}:{cfg.port}, data in {cfg.data}, "
          f"time zone {cfg.tz}, {len(hub.book.accounts)} account(s))", flush=True)
    try:
        uvicorn.run(app, host=cfg.host, port=cfg.port, proxy_headers=True, forwarded_allow_ips="127.0.0.1",
                    log_level=os.environ.get("LIFER_LOG_LEVEL", "info"))
    finally:
        hub.close()
        store.close()


def hash_password() -> None:
    from .config import hash_password as make
    pw = getpass.getpass("New password (at least 10 characters): ")
    if pw != getpass.getpass("Again: "):
        sys.exit("The two passwords differ.")
    try:
        print(f"LIFER_PASSWORD_HASH={make(pw)}")
    except ValueError as exc:
        sys.exit(str(exc))


def revoke_all() -> None:
    from .store import Store
    data = Path(os.environ.get("LIFER_DATA") or Path.cwd() / "data-server").expanduser().resolve()
    if not (data / "server.db").exists():
        sys.exit(f"No server.db in {data} (set LIFER_DATA).")
    store = Store(data / "server.db")
    n = store.revoke_all()
    store.close()
    print(f"Signed out: {n} token(s) revoked, all web sessions closed.")


def main(argv: list[str]) -> None:
    cmd = argv[1] if len(argv) > 1 else "serve"
    commands = {"serve": serve, "hash-password": hash_password, "revoke-all": revoke_all}
    if cmd not in commands:
        sys.exit(__doc__)
    commands[cmd]()


if __name__ == "__main__":
    main(sys.argv)
