"""The server's own small web pages, behind the owner's password:

    /login              the OAuth login claude.ai sends the browser to (and the login of the pages below)
    /accounts           the accounts on this server; create one
    /accounts/{id}      connect devices (the cloud URL and token to paste in the app), link a Turso database,
                        disconnect, remove
    /files/{token}      a PDF made by document_pdf or payslip_pdf (the link itself is the key, 15 minutes)
    /health             for monitoring

Secrets (cloud tokens) only ever appear here, never in the chat."""
import html
from typing import Callable, Optional
from urllib.parse import quote

import anyio
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from lifer.db import BUSINESS, PERSONAL

from .auth import Gate, LiferOAuthProvider
from .config import Config
from .hub import Hub
from .store import Store

COOKIE = "lifer_session"
SESSION_TTL = 12 * 3600
HEADERS = {"Cache-Control": "no-store", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
           "Referrer-Policy": "no-referrer",
           "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"}

CSS = """
body{font-family:system-ui,-apple-system,'Segoe UI',sans-serif;max-width:720px;margin:40px auto;padding:0 18px;
color:#1d2433;background:#f6f7fb;line-height:1.5}
h1{font-size:1.5rem;margin:.2em 0 .6em}h2{font-size:1.1rem;margin:1.6em 0 .5em}
.card{background:#fff;border:1px solid #e3e6ee;border-radius:12px;padding:18px 20px;margin:14px 0}
label{display:block;font-weight:600;margin:.7em 0 .25em}
input[type=text],input[type=password],input[type=url],select{width:100%;box-sizing:border-box;padding:9px 11px;
border:1px solid #c9cfdc;border-radius:8px;font:inherit}
button{margin-top:12px;padding:9px 16px;border:0;border-radius:8px;background:#4f46e5;color:#fff;font:inherit;
cursor:pointer}button.danger{background:#c0392b}button.plain{background:#e8eaf2;color:#1d2433}
code{display:block;word-break:break-all;background:#f0f2f8;border-radius:6px;padding:8px 10px;margin:.3em 0}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:7px 4px;border-bottom:1px solid #eceff5}
.muted{color:#6b7385;font-size:.92rem}.err{color:#c0392b;font-weight:600}.ok{color:#1e8449;font-weight:600}
.row{display:flex;gap:10px;align-items:center;justify-content:space-between}form.inline{display:inline}
"""


def esc(x) -> str:
    return html.escape("" if x is None else str(x), quote=True)


def page(title: str, body: str, status: int = 200, top: str = "") -> HTMLResponse:
    doc = (f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport "
           f"content='width=device-width,initial-scale=1'><title>{esc(title)} · Lifer</title><style>{CSS}</style>"
           f"</head><body>{top}<h1>{esc(title)}</h1>{body}</body></html>")
    return HTMLResponse(doc, status_code=status, headers=HEADERS)


def safe_next(target: Optional[str]) -> str:
    """Only paths on this server: never an absolute URL (an open redirect)."""
    t = (target or "").strip()
    return t if t.startswith("/") and not t.startswith("//") and "\\" not in t else "/accounts"


def setup(server, cfg: Config, store: Store, hub: Hub, provider: LiferOAuthProvider, gate: Gate) -> None:

    # ---- sessions --------------------------------------------------------------------------
    def session(request: Request) -> Optional[tuple[str, str]]:
        sid = request.cookies.get(COOKIE)
        csrf = store.session_csrf(sid) if sid else None
        return (sid, csrf) if csrf else None

    def to_login(request: Request) -> RedirectResponse:
        return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)

    def set_cookie(resp: Response, sid: str) -> None:
        resp.set_cookie(COOKIE, sid, max_age=SESSION_TTL, httponly=True, secure=cfg.secure, samesite="lax", path="/")

    async def form_checked(request: Request) -> Optional[dict]:
        """The posted form, when the session is valid and the CSRF token matches; None otherwise."""
        s = session(request)
        if s is None:
            return None
        form = await request.form()
        if form.get("csrf") != s[1]:
            return None
        return {k: str(v) for k, v in form.items()}

    def top_bar(csrf: str) -> str:
        return (f"<div class=row><a href='/accounts'>Accounts</a><form class=inline method=post action='/logout'>"
                f"<input type=hidden name=csrf value='{esc(csrf)}'><button class=plain>Sign out</button></form></div>")

    # ---- login -------------------------------------------------------------------------------
    def login_form(req: str, nxt: str, error: str = "", status: int = 200) -> HTMLResponse:
        who = ""
        if req:
            p = store.pending(req)
            if p is None:
                return page("Sign in", "<p class=err>This sign-in request has expired. Start again from Claude.</p>",
                            400)
            who = (f"<p><b>{esc(p['client_name'] or 'An application')}</b> wants to use your Lifer data: read "
                   "and change your accounts. Enter your Lifer server password to allow it.</p>")
        msg = f"<p class=err>{esc(error)}</p>" if error else ""
        if gate.locked():
            msg = "<p class=err>Too many wrong passwords. Try again in 15 minutes.</p>"
        body = (f"<div class=card>{who}{msg}<form method=post action='/login'>"
                f"<input type=hidden name=req value='{esc(req)}'><input type=hidden name=next value='{esc(nxt)}'>"
                "<label for=pw>Password</label><input id=pw type=password name=password autofocus "
                "autocomplete=current-password required><button>Sign in</button></form></div>")
        return page("Sign in to Lifer", body, status)

    @server.custom_route("/login", methods=["GET"])
    async def login_page(request: Request) -> Response:
        return login_form(request.query_params.get("req", ""), request.query_params.get("next", ""))

    @server.custom_route("/login", methods=["POST"])
    async def login_post(request: Request) -> Response:
        form = await request.form()
        req, nxt = str(form.get("req", "")), str(form.get("next", ""))
        if gate.locked() or not await gate.check(str(form.get("password", ""))):
            return login_form(req, nxt, "Wrong password.", 401)
        sid, _csrf = store.add_session(SESSION_TTL)
        if req:
            target = provider.approve(req)
            if target is None:
                return page("Sign in", "<p class=err>This sign-in request has expired. Start again from Claude.</p>",
                            400)
            resp: Response = RedirectResponse(target, status_code=302)
        else:
            resp = RedirectResponse(safe_next(nxt), status_code=303)
        set_cookie(resp, sid)
        return resp

    @server.custom_route("/logout", methods=["POST"])
    async def logout(request: Request) -> Response:
        if await form_checked(request) is not None:
            store.drop_session(request.cookies.get(COOKIE, ""))
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(COOKIE, path="/")
        return resp

    # ---- accounts ------------------------------------------------------------------------------
    def cloud_line(info: dict) -> str:
        if info.get("cloud") == "not connected":
            return "<span class=muted>not connected to a cloud database</span>"
        extra = f" · last sync {esc(info.get('last_sync'))}" if info.get("last_sync") else ""
        err = f" <span class=err>{esc(info.get('cloud_error'))}</span>" if info.get("cloud_error") else ""
        return f"cloud: {esc(info.get('cloud'))}{extra}{err}"

    @server.custom_route("/accounts", methods=["GET"])
    async def accounts_page(request: Request) -> Response:
        s = session(request)
        if s is None:
            return to_login(request)
        csrf = s[1]
        rows = "".join(
            f"<tr><td><a href='/accounts/{esc(a.id)}'>{esc(hub.title(a))}</a></td><td>{esc(hub.info(a)['kind'])}</td>"
            f"<td>{cloud_line(hub.cloud_info(a.id))}</td></tr>" for a in hub.book.accounts)
        msg = request.query_params.get("msg", "")
        auto = ("A new account also gets its own Turso cloud database." if hub.turso is not None else
                "Without Turso credentials on the server, link a cloud database on the account's page after creating "
                "it.")
        body = (f"<p class=ok>{esc(msg)}</p>" if msg else "") + (
            f"<div class=card><table><tr><th>Account</th><th>Kind</th><th>Cloud</th></tr>{rows}</table></div>"
            "<h2>New account</h2><div class=card><form method=post action='/accounts/new'>"
            f"<input type=hidden name=csrf value='{esc(csrf)}'><label for=n>Name</label>"
            "<input id=n type=text name=name required maxlength=60><label for=k>Kind</label><select id=k name=kind>"
            "<option value=personal>Personal: goals, schedule, habits</option>"
            "<option value=business>Business: invoices, books, payroll</option></select>"
            f"<p class=muted>{esc(auto)}</p><button>Create</button></form></div>")
        return page("Your Lifer accounts", body, top=top_bar(csrf))

    async def in_thread(fn: Callable, *args):
        return await anyio.to_thread.run_sync(lambda: fn(*args))

    @server.custom_route("/accounts/new", methods=["POST"])
    async def account_new(request: Request) -> Response:
        form = await form_checked(request)
        if form is None:
            return to_login(request)
        kind = BUSINESS if form.get("kind") == "business" else PERSONAL
        try:
            acc = await in_thread(hub.create, kind, form.get("name", ""))
        except ValueError as exc:
            return RedirectResponse(f"/accounts?msg={quote(str(exc))}", status_code=303)
        note = "Account created."
        if hub.turso is not None:
            try:
                url, token = await in_thread(hub.turso.create_database, f"lifer-{acc.id}")
                await in_thread(hub.link, acc.id, url, token, "upload")
                note = "Account created with its cloud database."
            except Exception as exc:
                note = f"Account created, but its cloud database could not be made: {exc}"
        return RedirectResponse(f"/accounts/{quote(acc.id)}?msg={quote(note)}", status_code=303)

    @server.custom_route("/accounts/{aid}", methods=["GET"])
    async def account_page(request: Request) -> Response:
        s = session(request)
        if s is None:
            return to_login(request)
        csrf, aid = s[1], request.path_params["aid"]
        acc = hub.book.get(aid)
        if acc is None:
            return page("Not found", "<p>This account no longer exists.</p><p><a href='/accounts'>Accounts</a></p>",
                        404, top_bar(csrf))
        db = hub.dbs.get(aid) or await in_thread(hub._open, aid)
        info = hub.cloud_info(aid)
        hidden = f"<input type=hidden name=csrf value='{esc(csrf)}'>"
        msg = request.query_params.get("msg", "")
        out = [f"<p class=ok>{esc(msg)}</p>" if msg else "",
               f"<div class=card><p>{esc(hub.info(acc)['kind'].capitalize())} account · {cloud_line(info)}</p></div>"]
        if info.get("cloud") != "not connected":
            out.append(
                "<h2>Connect your phone or PC</h2><div class=card><p>In the Lifer app: <b>Settings → Cloud sync</b>, "
                "paste these two values, then choose <b>Download</b> (the app gets this account).</p>"
                f"<label>Database URL</label><code>{esc(db.get_setting('cloud_url'))}</code>"
                f"<label>Token</label><code>{esc(db.get_setting('cloud_token'))}</code>"
                "<p class=muted>The token gives full access to this account's data. Keep it private.</p></div>"
                f"<h2>Disconnect</h2><div class=card><form method=post action='/accounts/{esc(aid)}/unlink'>{hidden}"
                "<p class=muted>The server stops syncing this account. The cloud database and your devices keep "
                "their data.</p><button class=plain>Disconnect from the cloud</button></form></div>")
        else:
            make = ""
            if hub.turso is not None:
                make = (f"<form method=post action='/accounts/{esc(aid)}/create-db'>{hidden}<button>Create a new "
                        "cloud database for it</button></form><p class=muted>or link one you already have:</p>")
            out.append(
                f"<h2>Cloud database</h2><div class=card>{make}<form method=post action='/accounts/{esc(aid)}/link'>"
                f"{hidden}<label for=u>Database URL</label><input id=u type=text name=url required "
                "placeholder='libsql://name-org.turso.io'><label for=t>Token</label><input id=t type=password "
                "name=token required autocomplete=off><label for=m>Which data to keep</label><select id=m name=mode>"
                "<option value=auto>Automatic: whichever side has data</option>"
                "<option value=download>The cloud's (replaces the copy on this server)</option>"
                "<option value=upload>This server's (replaces the cloud database)</option></select>"
                "<p class=muted>Use the URL shown in the app under Settings → Cloud sync, and a token made with "
                "<b>turso db tokens create &lt;name&gt;</b>.</p><button>Link</button></form></div>")
        out.append(
            f"<h2>Remove from this server</h2><div class=card><form method=post action='/accounts/{esc(aid)}/remove'>"
            f"{hidden}<p class=muted>Claude loses access to it. Its cloud database and your devices keep their data. "
            "Type the account's name to confirm.</p><input type=text name=confirm required autocomplete=off>"
            "<button class=danger>Remove</button></form></div>")
        return page(hub.title(acc), "".join(out), top=top_bar(csrf))

    def account_action(path: str, run: Callable[[str, dict], str]) -> None:
        @server.custom_route(f"/accounts/{{aid}}/{path}", methods=["POST"])
        async def action(request: Request) -> Response:
            form = await form_checked(request)
            if form is None:
                return to_login(request)
            aid = request.path_params["aid"]
            if hub.book.get(aid) is None:
                return RedirectResponse("/accounts", status_code=303)
            try:
                note = await in_thread(run, aid, form)
            except Exception as exc:     # cloud errors, wrong token, refusals: shown on the page
                note = f"Not done: {exc}"
            target = "/accounts" if path == "remove" and note.startswith("Removed") else f"/accounts/{quote(aid)}"
            return RedirectResponse(f"{target}?msg={quote(note)}", status_code=303)
        action.__name__ = f"account_{path.replace('-', '_')}"

    def do_link(aid: str, form: dict) -> str:
        mode = form.get("mode", "auto")
        used = hub.link(aid, form.get("url", ""), form.get("token", ""), mode if mode in ("auto", "download", "upload")
                        else "auto")
        return "Linked: this server's copy was replaced by the cloud's." if used == "download" else \
            "Linked: the cloud database now holds this account."

    def do_create_db(aid: str, form: dict) -> str:
        if hub.turso is None:
            raise ValueError("This server has no Turso credentials.")
        url, token = hub.turso.create_database(f"lifer-{aid}")
        hub.link(aid, url, token, "upload")
        return "Cloud database created and linked."

    def do_unlink(aid: str, form: dict) -> str:
        hub.unlink(aid)
        return "Disconnected from the cloud."

    def do_remove(aid: str, form: dict) -> str:
        acc = hub.book.get(aid)
        if form.get("confirm", "").strip().casefold() != hub.title(acc).casefold():
            raise ValueError("the name typed doesn't match.")
        hub.remove(aid)
        return f"Removed {hub.title(acc)} from this server."

    account_action("link", do_link)
    account_action("create-db", do_create_db)
    account_action("unlink", do_unlink)
    account_action("remove", do_remove)

    # ---- files and health -------------------------------------------------------------------------
    @server.custom_route("/files/{token}", methods=["GET"])
    async def download(request: Request) -> Response:
        d = store.download(request.path_params["token"])
        if d is None or hub.book.get(d["account"]) is None:
            return page("Link expired", "<p>This download link has expired. Ask Claude for a new one.</p>", 404)

        def make() -> tuple[bytes, str]:
            from lifer.business import docs, pdf
            _acc, db = hub.get(d["account"])
            if d["what"] == "doc":
                row = docs.doc(db, d["ref"])
                if row is None:
                    raise LookupError
                return pdf.document(db, d["ref"]), pdf.file_name(row)
            if db.one("SELECT id FROM biz_payslips WHERE id=?", (d["ref"],)) is None:
                raise LookupError
            return pdf.payslip(db, d["ref"]), f"payslip-{d['ref']}.pdf"
        try:
            data, name = await anyio.to_thread.run_sync(make)
        except LookupError:
            return page("Not found", "<p>This document no longer exists.</p>", 404)
        return Response(data, media_type="application/pdf",
                        headers={**HEADERS, "Content-Disposition": f'inline; filename="{name}"'})

    @server.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> Response:
        return JSONResponse({"ok": True, "accounts": len(hub.book.accounts)})

    @server.custom_route("/", methods=["GET"])
    async def root(request: Request) -> Response:
        return RedirectResponse("/accounts", status_code=303)
