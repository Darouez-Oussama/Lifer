"""OAuth 2.1 for claude.ai, with the owner's password as the only way in.

The MCP SDK serves the standard endpoints (metadata, /register, /authorize, /token); this provider stores clients,
codes and tokens in server.db. /authorize sends the browser to our /login page; a right password issues the code and
goes back to Claude. The same login also opens the owner's web pages (a session cookie)."""
import asyncio
import time
from typing import Optional

from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizationParams, AuthorizeError,
                                      RefreshToken, TokenError, construct_redirect_uri)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from .config import Config, verify_password
from .store import Store, new_secret

SCOPE = "lifer"
ACCESS_TTL = 3600                 # 1 hour
REFRESH_TTL = 90 * 24 * 3600      # 90 days
LOCK_AFTER, LOCK_WINDOW = 10, 15 * 60   # 10 wrong passwords in 15 minutes lock the login for the rest of the window


class LiferOAuthProvider:
    def __init__(self, cfg: Config, store: Store):
        self.cfg, self.store = cfg, store

    # ---- clients ------------------------------------------------------------
    async def get_client(self, client_id: str) -> Optional[OAuthClientInformationFull]:
        info = self.store.client(client_id)
        return OAuthClientInformationFull.model_validate_json(info) if info else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        self.store.add_client(client_info.client_id, client_info.model_dump_json())

    # ---- authorization: hand over to the login page -------------------------
    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if not params.code_challenge:
            raise AuthorizeError("invalid_request", "PKCE is required")
        rid = self.store.add_pending({
            "client_id": client.client_id, "client_name": client.client_name or "", "state": params.state,
            "scopes": params.scopes or [SCOPE], "code_challenge": params.code_challenge,
            "redirect_uri": str(params.redirect_uri),
            "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly, "resource": params.resource,
        })
        return f"{self.cfg.public_url}/login?req={rid}"

    def approve(self, rid: str) -> Optional[str]:
        """The password was right: make the code and return where the browser goes next (back to Claude)."""
        p = self.store.pending(rid)
        if p is None:
            return None
        self.store.drop_pending(rid)
        code = new_secret()
        self.store.add_code(code, {k: p[k] for k in ("client_id", "scopes", "code_challenge", "redirect_uri",
                                                    "redirect_uri_provided_explicitly", "resource")})
        return construct_redirect_uri(p["redirect_uri"], code=code, state=p["state"])

    # ---- codes and tokens -----------------------------------------------------
    async def load_authorization_code(self, client: OAuthClientInformationFull,
                                      authorization_code: str) -> Optional[AuthorizationCode]:
        d = self.store.code(authorization_code)
        if d is None or d["client_id"] != client.client_id:
            return None
        return AuthorizationCode(code=authorization_code, scopes=d["scopes"], expires_at=d["expires_at"],
                                 client_id=d["client_id"], code_challenge=d["code_challenge"],
                                 redirect_uri=d["redirect_uri"],
                                 redirect_uri_provided_explicitly=d["redirect_uri_provided_explicitly"],
                                 resource=d["resource"], subject="owner")

    def _issue(self, client_id: str, scopes: list[str], resource: Optional[str], family: str) -> OAuthToken:
        access, refresh = new_secret(), new_secret()
        self.store.add_token(access, "access", client_id, scopes, resource, family, ACCESS_TTL)
        self.store.add_token(refresh, "refresh", client_id, scopes, resource, family, REFRESH_TTL)
        return OAuthToken(access_token=access, token_type="Bearer", expires_in=ACCESS_TTL, scope=" ".join(scopes),
                          refresh_token=refresh)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull,
                                          authorization_code: AuthorizationCode) -> OAuthToken:
        if not self.store.drop_code(authorization_code.code):   # a code works once
            raise TokenError("invalid_grant", "authorization code already used")
        return self._issue(client.client_id, authorization_code.scopes, authorization_code.resource, new_secret())

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> Optional[RefreshToken]:
        r = self.store.token(refresh_token, "refresh")
        if r is None or r["client_id"] != client.client_id:
            return None
        return RefreshToken(token=refresh_token, client_id=r["client_id"], scopes=r["scopes"].split(),
                            expires_at=int(r["expires"]), resource=r["resource"], subject="owner")

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken,
                                     scopes: list[str]) -> OAuthToken:
        r = self.store.token(refresh_token.token, "refresh")
        if r is None or not self.store.drop_token(refresh_token.token):   # rotation: each refresh token works once
            raise TokenError("invalid_grant", "refresh token already used")
        family = r["family"]
        self.store.drop_access(family)
        return self._issue(client.client_id, scopes or refresh_token.scopes, refresh_token.resource, family)

    async def load_access_token(self, token: str) -> Optional[AccessToken]:
        r = self.store.token(token, "access")
        if r is None:
            return None
        return AccessToken(token=token, client_id=r["client_id"], scopes=r["scopes"].split(), expires_at=int(r["expires"]),
                           resource=r["resource"], subject="owner")

    async def revoke_token(self, token) -> None:
        for kind in ("access", "refresh"):
            r = self.store.token(token.token, kind)
            if r is not None:
                self.store.drop_family(r["family"])

    async def exchange_identity_assertion(self, client, params) -> OAuthToken:
        raise TokenError("unsupported_grant_type", "not supported")


# ---- the password check, shared by the OAuth login and the owner's pages ----------
class Gate:
    def __init__(self, cfg: Config, store: Store):
        self.cfg, self.store = cfg, store

    def locked(self) -> bool:
        return self.store.fails_since(LOCK_WINDOW) >= LOCK_AFTER

    async def check(self, password: str) -> bool:
        if self.locked():
            return False
        ok = await asyncio.to_thread(verify_password, password or "", self.cfg.password_hash)
        if ok:
            self.store.clear_fails()
            return True
        self.store.add_fail()
        await asyncio.sleep(1.0)        # slows down guessing
        return False


def now() -> float:
    return time.time()
