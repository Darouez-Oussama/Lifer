"""The MCP server (server/lifer_mcp): tools through an in-process MCP client, previews that write nothing, lock
refusals, sync with a mock Turso, and the OAuth login over HTTP. Needs server/requirements.txt (skipped otherwise)."""
import asyncio
import base64
import hashlib
import json
import re
import secrets
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

pytest.importorskip("mcp")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "server"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hrana_mock import MockTurso  # noqa: E402
from lifer.business import ledger  # noqa: E402
from lifer.db import Database  # noqa: E402
from lifer.sync import CloudSync  # noqa: E402
from lifer_mcp.app import build_mcp, transport_security  # noqa: E402
from lifer_mcp.auth import Gate, LiferOAuthProvider  # noqa: E402
from lifer_mcp.common import Ctx  # noqa: E402
from lifer_mcp.config import Config, hash_password  # noqa: E402
from lifer_mcp.hub import Hub  # noqa: E402
from lifer_mcp.store import Store  # noqa: E402
from mcp import Client  # noqa: E402

T = date.today()
PASSWORD = "correct horse battery"


class ToolFailed(Exception):
    pass


@pytest.fixture
def hub(tmp_path):
    h = Hub(tmp_path / "data", sync=False)
    h.start()
    yield h
    h.close()


def session(hub, body, store=None):
    """Run `body(call, fail)` against the server's tools in-process."""
    srv = build_mcp(Ctx(hub, "http://localhost:8765", store))

    async def main():
        async with Client(srv) as c:
            async def call(tool, **args):
                r = await c.call_tool(tool, args)
                text = r.content[0].text if r.content else ""
                if r.is_error:
                    raise ToolFailed(text)
                return json.loads(text)

            async def fail(tool, **args):
                with pytest.raises(ToolFailed) as e:
                    await call(tool, **args)
                return str(e.value)
            await body(call, fail)
    asyncio.run(main())


def test_every_tool_has_a_description_and_annotations(hub):
    srv = build_mcp(Ctx(hub))

    async def main():
        async with Client(srv) as c:
            return (await c.list_tools()).tools
    tools = asyncio.run(main())
    assert len(tools) > 100
    for t in tools:
        assert t.description and t.annotations is not None, t.name
        if "confirm" in t.input_schema.get("properties", {}):
            assert t.annotations.destructive_hint, t.name


def test_personal_goal_schedule_and_work(hub):
    db = hub.dbs["main"]

    async def body(call, fail):
        accs = await call("list_accounts")
        assert [a["kind"] for a in accs["accounts"]] == ["personal"]
        goal = (await call("create_goal", title="Thesis", due=str(T + timedelta(days=30)), children=[
            {"title": "Research", "est_minutes": 300},
            {"title": "Write", "children": [{"title": "Intro", "est_minutes": 120}, {"title": "Body", "est_minutes": 600}]},
        ]))["created"]
        assert goal["total_est_min"] == 1020 and goal["health"] in ("on_track", "at_risk")
        research = goal["children"][0]["id"]
        # the plan was frozen before the goal existed: it is made again, as the app's Today screen does
        over = await call("get_overview")
        assert any(p["task_id"] == research for p in over["plan"])

        # a schedule: the preview saves nothing, confirm locks it
        args = dict(start=str(T), weeks=2, sessions=[{"weekday": T.weekday(), "start": "09:00", "end": "12:00"}])
        prev = await call("create_schedule", **args)
        assert prev["preview"]["minutes_per_week"] == 180
        assert db.scalar("SELECT count(*) FROM schedule_plans") == 0
        made = (await call("create_schedule", **args, confirm=True))["created"]
        assert made["locked"] and db.scalar("SELECT count(*) FROM schedule_plans") == 1
        # started schedules can't change: the lock trigger's refusal reaches Claude as a tool error
        msg = await fail("update_schedule", schedule_id=made["id"], **args, confirm=True)
        assert "lock" in msg.casefold()

        logged = await call("log_work", task_id=research, minutes=45, note="reading")
        assert logged["task_remaining_min"] == 255
        assert "locked" in (await fail("log_work", task_id=research, minutes=10, day=str(T - timedelta(days=3)))).casefold()
        assert "sub task" in await fail("log_work", task_id=goal["id"], minutes=10)

        proj = await call("get_projection", days=5)
        assert proj["goals"][0]["id"] == goal["id"]
        day = await call("get_day")
        assert sum(x["minutes"] for x in day["logs"]) == 45
        tree = await call("list_tasks")
        assert tree["goals"][0]["logged_min"] == 45

        # delete needs confirm
        await call("delete_task", task_id=goal["id"])
        assert db.scalar("SELECT deleted FROM tasks WHERE id=?", (goal["id"],)) == 0
        assert "business" in await fail("business_overview")
    session(hub, body)


def test_business_preview_writes_nothing_then_confirm(hub, tmp_path):
    store = Store(tmp_path / "server.db")

    async def body(call, fail):
        acc = (await call("create_account", kind="business", name="Shop"))["created"]
        db = hub.dbs[acc["id"]]
        await call("setup_business", account="Shop", name="My Shop", currency="TND", tax_name="VAT",
                   tax_rate_percent="19")
        await call("save_contact", account="Shop", name="Ali")
        await call("save_contact", account="Shop", name="Parts Ltd", supplier=True)
        chair = (await call("save_item", account="Shop", name="Chair", price="120.5", cost="60", track_stock=True,
                            sale_taxes=["VAT"], purchase_taxes=["VAT"]))["item"]
        assert chair["price"] == "120.500"

        bill = (await call("save_draft", account="Shop", kind="bill", contact="Parts Ltd",
                           lines=[{"item": "Chair", "qty": "10"}]))["draft"]
        assert bill["total"] == "714.000"
        prev = (await call("issue_document", account="Shop", doc_id=bill["id"]))["preview"]
        assert prev["result"]["number"].startswith("BILL-")
        journal = prev["changes"]["journal"]["added"]
        assert {r["account"] for r in journal} == {"2000", "1200", "1300"}
        assert db.scalar("SELECT status FROM biz_docs WHERE id=?", (bill["id"],)) == "draft"
        assert db.scalar("SELECT count(*) FROM biz_journal") == 0
        done = (await call("issue_document", account="Shop", doc_id=bill["id"], confirm=True))["done"]
        assert done["number"] == prev["result"]["number"]        # the preview gave the real number

        inv = (await call("save_draft", account="Shop", kind="invoice", contact="Ali",
                          lines=[{"item": "Chair", "qty": "2"}, {"description": "Delivery", "price": "10"}]))["draft"]
        await call("issue_document", account="Shop", doc_id=inv["id"], confirm=True)
        await call("record_payment", account="Shop", side="customer", contact="Ali", amount="100", cash="Cash")
        assert db.scalar("SELECT count(*) FROM biz_payments") == 0
        paid = (await call("record_payment", account="Shop", side="customer", contact="Ali", amount="100",
                           cash="Cash", confirm=True))["done"]
        assert paid["matched"] == {str(inv["id"]): "100.000"}
        doc = await call("get_document", account="Shop", doc_id=inv["id"])
        assert doc["state"] == "part" and doc["left_to_pay"] == "196.790"
        # issued documents are locked: the trigger refuses, the tool says why
        assert "draft" in (await fail("delete_draft", account="Shop", doc_id=inv["id"])).casefold()

        await call("add_expense", account="Shop", amount="300", category="Rent", cash="Bank", confirm=True)
        pl = await call("business_report", account="Shop", report="profit_loss")
        assert pl["profit"] == "-169.000"
        assert (await call("business_report", account="Shop", report="check"))["ok"]
        assert ledger.problems(db) == []
        pdf = await call("document_pdf", account="Shop", doc_id=inv["id"])
        assert pdf["url"].startswith("http://localhost:8765/files/")
        assert "Only past days" in await fail("close_period", account="Shop", until=str(T), confirm=True)
        assert "personal" in await fail("get_overview", account="Shop")
    session(hub, body, store)
    store.close()


def test_changes_reach_the_phone_through_the_cloud(hub, tmp_path):
    cloud = MockTurso()
    try:
        assert hub.link("main", cloud.url, "secret") == "upload"

        async def make(call, fail):
            await call("create_goal", title="Marathon", due=str(T + timedelta(days=60)),
                       children=[{"title": "Base miles", "est_minutes": 900}])
        session(hub, make)
        assert hub.clouds["main"].sync_once()

        phone = Database(tmp_path / "phone.db")
        ps = CloudSync(phone)
        ps.connect(cloud.url, "secret", "download")
        assert {r[0] for r in phone.q("SELECT title FROM tasks WHERE deleted=0")} == {"Marathon", "Base miles"}

        # and the other way: the phone adds a goal, the server sees it after a sync
        from lifer import tasks
        tasks.create_task(phone, "Read 10 books", start=T, due=T + timedelta(days=90))
        assert ps.sync_once()
        assert hub.clouds["main"].sync_once()

        async def read(call, fail):
            titles = {g["title"] for g in (await call("list_tasks"))["goals"]}
            assert titles == {"Marathon", "Read 10 books"}
        session(hub, read)
        phone.close()
    finally:
        cloud.close()


# ---------------------------------------------------------------- OAuth over HTTP
def test_oauth_login_tokens_and_pages(tmp_path):
    from starlette.testclient import TestClient

    from lifer_mcp import web

    cfg = Config(data=tmp_path / "data", public_url="http://localhost", tz="UTC", password_hash=hash_password(PASSWORD))
    store = Store(tmp_path / "server.db")
    hub = Hub(cfg.data, sync=False)
    hub.start()
    provider = LiferOAuthProvider(cfg, store)
    server = build_mcp(Ctx(hub, cfg.public_url, store), provider, cfg.public_url)
    web.setup(server, cfg, store, hub, provider, Gate(cfg, store))
    app = server.streamable_http_app(transport_security=transport_security(cfg.public_host))
    mcp_headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
    callback = "https://claude.ai/api/mcp/auth_callback"
    try:
        with TestClient(app, base_url="http://localhost") as c:
            meta = c.get("/.well-known/oauth-authorization-server").json()
            assert meta["registration_endpoint"].endswith("/register")
            r = c.post("/mcp", json=init, headers=mcp_headers)
            assert r.status_code == 401 and "Bearer" in r.headers.get("www-authenticate", "")

            reg = c.post("/register", json={"redirect_uris": [callback], "client_name": "Claude",
                                            "grant_types": ["authorization_code", "refresh_token"],
                                            "response_types": ["code"], "token_endpoint_auth_method": "client_secret_post"})
            assert reg.status_code == 201, reg.text
            client = reg.json()
            verifier = secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            r = c.get("/authorize", params={"response_type": "code", "client_id": client["client_id"],
                                            "redirect_uri": callback, "code_challenge": challenge,
                                            "code_challenge_method": "S256", "state": "s1", "scope": "lifer"},
                      follow_redirects=False)
            assert r.status_code == 302
            login = urlparse(r.headers["location"])
            assert login.path == "/login"
            req = parse_qs(login.query)["req"][0]
            page = c.get(f"/login?req={req}")
            assert "Claude" in page.text and "Content-Security-Policy" in page.headers

            assert c.post("/login", data={"req": req, "password": "wrong"}, follow_redirects=False).status_code == 401
            r = c.post("/login", data={"req": req, "password": PASSWORD}, follow_redirects=False)
            assert r.status_code == 302
            back = urlparse(r.headers["location"])
            assert f"{back.scheme}://{back.netloc}{back.path}" == callback
            q = parse_qs(back.query)
            assert q["state"] == ["s1"]

            form = {"grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": callback,
                    "client_id": client["client_id"], "client_secret": client["client_secret"],
                    "code_verifier": verifier}
            tok = c.post("/token", data=form)
            assert tok.status_code == 200, tok.text
            tokens = tok.json()
            assert c.post("/token", data=form).status_code == 400      # a code works once

            r = c.post("/mcp", json=init, headers={**mcp_headers, "Authorization": f"Bearer {tokens['access_token']}"})
            assert r.status_code == 200 and '"lifer"' in r.text

            ref = {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                   "client_id": client["client_id"], "client_secret": client["client_secret"]}
            new = c.post("/token", data=ref)
            assert new.status_code == 200 and new.json()["access_token"] != tokens["access_token"]
            assert c.post("/token", data=ref).status_code == 400       # refresh tokens rotate
            old = c.post("/mcp", json=init, headers={**mcp_headers, "Authorization": f"Bearer {tokens['access_token']}"})
            assert old.status_code == 401                              # the old access token died with it

            # the owner's pages: the login above set the session cookie
            accounts = c.get("/accounts")
            assert accounts.status_code == 200 and "Personal" in accounts.text
            csrf = re.search(r"name=csrf value='([^']+)'", accounts.text).group(1)
            assert c.post("/accounts/new", data={"csrf": "forged", "name": "X", "kind": "business"},
                          follow_redirects=False).headers["location"].startswith("/login")
            r = c.post("/accounts/new", data={"csrf": csrf, "name": "Shop", "kind": "business"}, follow_redirects=False)
            assert r.status_code == 303 and "/accounts/" in r.headers["location"]
            assert len(hub.book.accounts) == 2
            assert c.get("/login?next=https://evil.example").status_code == 200
            r = c.post("/login", data={"next": "//evil.example", "password": PASSWORD}, follow_redirects=False)
            assert r.headers["location"] == "/accounts"                # no open redirect

            # lockout after too many wrong passwords, even with the right one
            for _ in range(10):
                store.add_fail()
            assert c.post("/login", data={"password": PASSWORD}, follow_redirects=False).status_code == 401
            c.cookies.clear()
            assert c.get("/accounts", follow_redirects=False).status_code == 303
            assert c.get("/files/nope").status_code == 404
            assert c.get("/health").json()["ok"]
    finally:
        hub.close()
        store.close()
