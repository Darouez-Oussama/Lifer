"""A tiny stand-in for Turso's HTTP API (Hrana /v2/pipeline) backed by sqlite3, for tests."""
from __future__ import annotations

import base64
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _cell(v):
    if v is None:
        return {"type": "null"}
    if isinstance(v, int):
        return {"type": "integer", "value": str(v)}
    if isinstance(v, float):
        return {"type": "float", "value": v}
    if isinstance(v, bytes):
        return {"type": "blob", "base64": base64.b64encode(v).decode()}
    return {"type": "text", "value": v}


def _arg(a):
    t = a["type"]
    if t == "null":
        return None
    if t == "integer":
        return int(a["value"])
    if t == "float":
        return float(a["value"])
    if t == "blob":
        b = a["base64"]
        return base64.b64decode(b + "=" * (-len(b) % 4))
    return a["value"]


class MockTurso:
    def __init__(self, token="secret", port=0):
        self.token = token
        self.conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        self.requests = 0
        self.offline = False
        mock = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                if mock.offline:
                    self.connection.close()
                    return
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path != "/v2/pipeline":
                    return self._send(404, {"error": "not found"})
                if self.headers.get("Authorization") != f"Bearer {mock.token}":
                    return self._send(401, {"error": "unauthorized"})
                mock.requests += 1
                with mock.lock:
                    res = [mock._handle(r) for r in json.loads(body)["requests"]]
                self._send(200, {"baton": None, "base_url": None, "results": res})

            def _send(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()

    def _exec(self, stmt):
        cur = self.conn.execute(stmt["sql"], [_arg(a) for a in stmt.get("args", [])])
        rows = cur.fetchall()
        cols = [{"name": d[0]} for d in (cur.description or [])]
        return {"cols": cols, "rows": [[_cell(v) for v in r] for r in rows],
                "affected_row_count": max(cur.rowcount, 0), "last_insert_rowid": None}

    def _handle(self, r):
        if r["type"] == "close":
            return {"type": "ok", "response": {"type": "close"}}
        if r["type"] == "execute":
            try:
                return {"type": "ok", "response": {"type": "execute", "result": self._exec(r["stmt"])}}
            except sqlite3.Error as e:
                return {"type": "error", "error": {"message": str(e)}}
        if r["type"] == "batch":
            results, errors = [], []

            def ok(cond):
                t = cond["type"]
                if t == "ok":
                    return results[cond["step"]] is not None
                if t == "error":
                    return errors[cond["step"]] is not None
                if t == "not":
                    return not ok(cond["cond"])
                if t == "and":
                    return all(ok(c) for c in cond["conds"])
                if t == "or":
                    return any(ok(c) for c in cond["conds"])
                raise ValueError(t)

            for step in r["batch"]["steps"]:
                if "condition" in step and step["condition"] and not ok(step["condition"]):
                    results.append(None)
                    errors.append(None)
                    continue
                try:
                    results.append(self._exec(step["stmt"]))
                    errors.append(None)
                except sqlite3.Error as e:
                    results.append(None)
                    errors.append({"message": str(e)})
            return {"type": "ok", "response": {"type": "batch",
                                               "result": {"step_results": results, "step_errors": errors}}}
        return {"type": "error", "error": {"message": "unsupported " + r["type"]}}

    def q(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchall()
