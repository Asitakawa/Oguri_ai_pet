"""Small SQLite store for redacted Agent lifecycle events."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import List

from core.agent_runtime import AgentEvent


class AgentEventStore:
    """Persist a bounded event history without keeping a database connection open."""

    def __init__(self, path: str, max_events: int = 1000) -> None:
        self.path = path
        self.max_events = max(1, int(max_events))
        self._lock = threading.Lock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        return connection

    def _initialize(self) -> None:
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._lock, self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS agent_events ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, "
                "request_id TEXT NOT NULL, timestamp REAL NOT NULL, payload TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_events_timestamp "
                "ON agent_events(timestamp DESC, id DESC)"
            )
            # Enforce the retention policy at startup as well as on writes.
            # This handles an older database created with a larger limit and
            # keeps a long-running app from carrying stale rows forever.
            self._prune(connection)

    def _prune(self, connection: sqlite3.Connection) -> None:
        connection.execute(
            "DELETE FROM agent_events WHERE id NOT IN ("
            "SELECT id FROM agent_events ORDER BY timestamp DESC, id DESC LIMIT ?)",
            (self.max_events,),
        )

    def append(self, event: AgentEvent) -> None:
        payload = json.dumps(event.payload, ensure_ascii=False, separators=(",", ":"))
        with self._lock, self._connect() as connection:
            connection.execute(
                "INSERT INTO agent_events(kind, request_id, timestamp, payload) VALUES (?, ?, ?, ?)",
                (event.kind, event.request_id, event.timestamp, payload),
            )
            self._prune(connection)

    def recent(self, limit: int = 50) -> List[dict]:
        bounded = _bounded_limit(limit, self.max_events)
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT kind, request_id, timestamp, payload FROM agent_events "
                "ORDER BY timestamp DESC, id DESC LIMIT ?", (bounded,)
            ).fetchall()
        result = []
        for kind, request_id, timestamp, payload in rows:
            try:
                decoded = json.loads(payload)
                if not isinstance(decoded, dict):
                    decoded = {}
            except (TypeError, ValueError, json.JSONDecodeError):
                decoded = {}
            result.append({
                "kind": kind,
                "requestId": request_id,
                "timestamp": timestamp,
                "payload": decoded,
            })
        return result

    def clear(self) -> None:
        """Delete all persisted traces for the local privacy control."""
        with self._lock, self._connect() as connection:
            connection.execute("DELETE FROM agent_events")


def _bounded_limit(value: object, maximum: int, default: int = 50) -> int:
    """Return a safe positive limit for API and internal callers."""
    try:
        requested = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        requested = default
    return max(1, min(maximum, requested))
