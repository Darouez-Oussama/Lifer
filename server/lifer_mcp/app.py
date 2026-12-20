"""The MCP server and the web application around it."""
from pathlib import Path
from typing import Optional

from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from . import __version__, tools_accounts, tools_business, tools_personal
from .common import Ctx

INSTRUCTIONS = (Path(__file__).parent / "instructions.md").read_text(encoding="utf-8")


def build_mcp(ctx: Ctx, provider=None, public_url: str = "") -> MCPServer:
    """The MCP server with every tool. With a provider it requires OAuth (the real server); without, it is open
    (tests talk to it in-process)."""
    auth: Optional[AuthSettings] = None
    if provider is not None:
        from .auth import SCOPE
        auth = AuthSettings(
            issuer_url=public_url, resource_server_url=f"{public_url}/mcp",
            client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=[SCOPE],
                                                                  default_scopes=[SCOPE]),
            revocation_options=RevocationOptions(enabled=True), required_scopes=[SCOPE],
            validate_token_resource=False,   # every token this server issues is for this server only
        )
    server = MCPServer("lifer", title="Lifer", instructions=INSTRUCTIONS, version=__version__,
                       website_url=public_url or None, auth_server_provider=provider, auth=auth)
    tools_accounts.setup(server, ctx)
    tools_personal.setup(server, ctx)
    tools_business.setup(server, ctx)
    return server


def transport_security(public_host: str) -> TransportSecuritySettings:
    """Only requests addressed to our own host name reach /mcp (DNS rebinding protection)."""
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[public_host, "127.0.0.1:*", "localhost:*"],
        allowed_origins=[f"https://{public_host}", "https://claude.ai", "https://claude.com",
                         "http://127.0.0.1:*", "http://localhost:*"],
    )
