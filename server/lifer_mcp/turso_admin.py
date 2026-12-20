"""Optional: create a Turso database (and a token for it) for a new account, through the Turso Platform API.

Needs TURSO_API_TOKEN (a Platform API token: `turso auth api-tokens mint lifer-mcp`) and TURSO_ORG (`turso org list`).
Standard library only, like lifer/sync.py."""
import json
import re
import urllib.error
import urllib.request
from typing import Optional

from lifer.sync import CloudError, _ssl_context

API = "https://api.turso.tech/v1"


class Turso:
    def __init__(self, token: str, org: str, group: str = "default", api: str = API):
        self.token, self.org, self.group, self.api = token, org, group, api.rstrip("/")

    def _call(self, method: str, path: str, body: Optional[dict] = None) -> dict:
        req = urllib.request.Request(f"{self.api}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            raise CloudError(f"Turso refused ({e.code}): {detail}") from None
        except (urllib.error.URLError, OSError) as e:
            raise CloudError(f"Turso can't be reached: {e}") from None

    def create_database(self, name: str) -> tuple[str, str]:
        """(libsql URL, full-access token) of a new database."""
        name = re.sub(r"[^a-z0-9-]", "-", name.lower())[:64].strip("-")
        out = self._call("POST", f"/organizations/{self.org}/databases", {"name": name, "group": self.group})
        host = (out.get("database") or {}).get("Hostname")
        if not host:
            raise CloudError(f"Turso did not return the new database's address: {out}")
        tok = self._call("POST", f"/organizations/{self.org}/databases/{name}/auth/tokens"
                                 "?expiration=never&authorization=full-access").get("jwt")
        if not tok:
            raise CloudError("Turso did not return a token for the new database.")
        return f"libsql://{host}", tok
