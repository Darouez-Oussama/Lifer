"""What every tool module shares: the registration helper, error handling, and parsing of dates and amounts."""
import functools
import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Callable, Optional

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from lifer.sync import CloudError

from .hub import Hub

AccountArg = Annotated[Optional[str], Field(
    description="Account name or id (see list_accounts). May be left out when there is only one account of the "
                "kind this tool works on.")]
ConfirmArg = Annotated[bool, Field(
    description="false (default): only preview what would happen, nothing is written. Show the preview to the user, "
                "and call again with true once they agree.")]
DateArg = Annotated[Optional[str], Field(description="A date, YYYY-MM-DD. Left out: today.")]


@dataclass
class Ctx:
    hub: Hub
    public_url: str = ""
    store: Any = None          # store.Store, for download links


def _plain(x):
    if isinstance(x, (date, datetime)):
        return x.isoformat()
    if isinstance(x, sqlite3.Row):
        return dict(x)
    if isinstance(x, (set, frozenset)):
        return sorted(x)
    return str(x)


def to_json(result: Any) -> str:
    return json.dumps(result, ensure_ascii=False, default=_plain, separators=(",", ":"))


def register(server: MCPServer, *, read: bool = False, destructive: bool = False, idempotent: bool = False,
             title: Optional[str] = None) -> Callable:
    """@register(server, read=True) on a plain function makes it a tool. Domain errors (ValueError, a lock trigger's
    sqlite3 error, a cloud error) reach Claude with their message; anything else is reported as an internal error."""
    def deco(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return to_json(fn(*args, **kwargs))
            except ToolError:
                raise
            except (ValueError, KeyError, sqlite3.Error, CloudError) as exc:
                msg = (exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)) or type(exc).__name__
                msg = str(msg)
                if isinstance(exc, sqlite3.Error) and "locked" not in msg.casefold():
                    msg = f"Refused by the database: {msg}"
                raise ToolError(msg) from exc
        server.add_tool(wrapper, name=fn.__name__, title=title, description=(fn.__doc__ or "").strip(),
                        annotations=ToolAnnotations(title=title, read_only_hint=read, destructive_hint=destructive,
                                                    idempotent_hint=idempotent or read, open_world_hint=False),
                        structured_output=False)
        return fn
    return deco


def pday(s: Optional[str], default: Optional[date] = None) -> Optional[date]:
    if s is None or str(s).strip() == "":
        return default
    try:
        return date.fromisoformat(str(s).strip()[:10])
    except ValueError:
        raise ValueError(f"Not a date: {s!r} (use YYYY-MM-DD)") from None


def today_or(s: Optional[str]) -> date:
    return pday(s, date.today())


def need(value, what: str):
    if value is None:
        raise ValueError(f"{what} not found.")
    return value
