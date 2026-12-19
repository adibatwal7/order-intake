"""A small local review queue. Standard library only; binds to 127.0.0.1."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from .pipeline import ReviewError, approve, correct, queue, summary

INDEX = Path(__file__).parent / "static" / "index.html"


def order_view(store, catalog, order_ref):
    order = store.get_order(order_ref)
    if not order:
        return None
    request = store.get_request(order["request_id"])
    duplicates = [r for r in store.list_requests() if r["duplicate_of"] == request["id"]]
    return {"order": order, "request": request, "history": store.get_history(order_ref), "catalog": catalog,
            "duplicates": [{"id": d["id"], "text": d["text"], "note": d["note"], "disposition": d["disposition"]} for d in duplicates]}


def make_handler(store, catalog):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, body, content_type="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

        def do_GET(self):
            path = unquote(self.path.split("?")[0])
            if path == "/":
                self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/queue":
                self._send(200, {"queue": queue(store), "summary": summary(store)})
            elif path.startswith("/api/order/"):
                view = order_view(store, catalog, path.removeprefix("/api/order/"))
                self._send(200 if view else 404, view or {"error": "not found"})
            elif path.startswith("/api/request/"):
                request = store.get_request(path.removeprefix("/api/request/"))
                self._send(200 if request else 404, request or {"error": "not found"})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            parts = unquote(self.path).strip("/").split("/")
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                if len(parts) == 4 and parts[:2] == ["api", "order"] and parts[3] == "correct":
                    correct(store, catalog, parts[2], body.get("line"), sku=body.get("sku"), quantity=body.get("quantity"))
                elif len(parts) == 4 and parts[:2] == ["api", "order"] and parts[3] == "approve":
                    approve(store, parts[2])
                else:
                    return self._send(404, {"error": "not found"})
                self._send(200, order_view(store, catalog, parts[2]))
            except ReviewError as error:
                self._send(400, {"error": str(error)})
            except (ValueError, TypeError) as error:
                self._send(400, {"error": f"bad request: {error}"})

    return Handler


def serve(store, catalog, port=8000):
    # One connection is shared across request threads; the queue is single-user and local.
    import sqlite3
    path = store.db.execute("PRAGMA database_list").fetchone()[2]
    store.db.close()
    store.db = sqlite3.connect(path, check_same_thread=False)
    store.db.row_factory = sqlite3.Row
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(store, catalog))
    print(f"Review queue: http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
