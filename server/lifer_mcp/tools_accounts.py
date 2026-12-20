"""Account tools: list, create and rename Lifer accounts. Secrets (cloud tokens) never go through the chat: linking a
cloud database and seeing its token happen on the server's own web page."""
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from lifer.db import BUSINESS, PERSONAL

from .common import AccountArg, Ctx, register

KINDS = {"personal": PERSONAL, "business": BUSINESS}


def setup(server: MCPServer, ctx: Ctx) -> None:
    hub = ctx.hub

    @register(server, read=True, title="List accounts")
    def list_accounts() -> dict:
        """The Lifer accounts on this server: id, name, kind (personal or business) and cloud sync state.
        Call this first when you don't know which account to use."""
        return {"accounts": [hub.info(a) for a in hub.book.accounts],
                "manage_page": f"{ctx.public_url}/accounts"}

    @register(server, title="Create an account")
    def create_account(kind: Annotated[Literal["personal", "business"], Field(
                           description="personal: goals, schedule, habits. business: invoices, books, payroll.")],
                       name: Annotated[str, Field(description="A name for the account, unique on this server.")]
                       ) -> dict:
        """Create a new, empty Lifer account. When the server has Turso credentials, it also gets its own cloud
        database at once. The user then opens the returned page to see the cloud URL and token to enter in the
        app (Settings, Cloud) on the phone or PC. Never ask the user for tokens in the chat."""
        acc = hub.create(KINDS[kind], name)
        out = {"created": hub.info(acc)}
        if hub.turso is not None:
            try:
                url, token = hub.turso.create_database(f"lifer-{acc.id}")
                hub.link(acc.id, url, token, "upload")
                out["created"] = hub.info(acc)
            except Exception as exc:   # the account exists anyway; the cloud can be linked later on the web page
                out["cloud_error"] = str(exc)
        out["connect_devices_page"] = f"{ctx.public_url}/accounts/{acc.id}"
        out["next"] = ("Tell the user to open connect_devices_page (it asks for their Lifer server password) to "
                       "connect the app on their phone or PC to this account, or to link a cloud database.")
        if kind == "business":
            out["next"] += " Then call setup_business (name, currency, usual tax) before recording any amount."
        return out

    @register(server, idempotent=True, title="Rename an account")
    def rename_account(name: Annotated[str, Field(description="The new name.")], account: AccountArg = None) -> dict:
        """Rename an account."""
        acc = hub.rename(hub.find(account).id, name)
        return {"renamed": hub.info(acc)}
