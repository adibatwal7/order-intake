"""SQLite storage. Everything a reviewer sees survives a restart because it lives here."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    order_ref TEXT,
    text TEXT,
    raw TEXT NOT NULL,              -- the original input, untouched
    content_sha TEXT NOT NULL,
    disposition TEXT NOT NULL,      -- order | duplicate | duplicate_conflict | failed_input
    duplicate_of TEXT,
    note TEXT,
    received_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    order_ref TEXT PRIMARY KEY,     -- one draft per order reference (domain rule 4)
    request_id TEXT NOT NULL REFERENCES requests(id),
    status TEXT NOT NULL,           -- ready_for_review | needs_clarification | failed
    review_state TEXT NOT NULL,     -- unreviewed | corrected | approved
    proposal TEXT NOT NULL,         -- current proposal lines (model output plus reviewer edits)
    result TEXT NOT NULL,           -- checked lines, findings, total, clarification
    model_run TEXT NOT NULL,        -- mode, config, lookups, model's own clarification
    failure TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_ref TEXT NOT NULL,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""
JSON_COLUMNS = ("proposal", "result", "model_run", "detail")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    @staticmethod
    def _row(row):
        if row is None:
            return None
        data = dict(row)
        for column in JSON_COLUMNS:
            if data.get(column) is not None:
                data[column] = json.loads(data[column])
        return data

    # requests
    def get_request(self, request_id):
        return self._row(self.db.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone())

    def save_request(self, **fields):
        fields.setdefault("received_at", now())
        columns = ", ".join(fields)
        self.db.execute(f"INSERT OR REPLACE INTO requests ({columns}) VALUES ({', '.join('?' * len(fields))})", tuple(fields.values()))
        self.db.commit()

    def list_requests(self):
        return [self._row(r) for r in self.db.execute("SELECT * FROM requests ORDER BY rowid")]

    # orders
    def get_order(self, order_ref):
        return self._row(self.db.execute("SELECT * FROM orders WHERE order_ref = ?", (order_ref,)).fetchone())

    def save_order(self, order_ref, request_id, status, review_state, proposal, result, model_run, failure=None):
        existing = self.get_order(order_ref)
        stamp = now()
        self.db.execute(
            "INSERT OR REPLACE INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (order_ref, request_id, status, review_state, json.dumps(proposal), json.dumps(result),
             json.dumps(model_run), failure, existing["created_at"] if existing else stamp, stamp))
        self.db.commit()

    def list_orders(self):
        return [self._row(r) for r in self.db.execute("SELECT * FROM orders ORDER BY rowid")]

    # history
    def add_history(self, order_ref, actor, action, detail):
        self.db.execute("INSERT INTO history (order_ref, at, actor, action, detail) VALUES (?, ?, ?, ?, ?)",
                        (order_ref, now(), actor, action, json.dumps(detail)))
        self.db.commit()

    def get_history(self, order_ref):
        return [self._row(r) for r in self.db.execute("SELECT * FROM history WHERE order_ref = ? ORDER BY id", (order_ref,))]
