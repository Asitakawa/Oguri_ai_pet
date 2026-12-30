"""聊天记忆管理 — 线程安全 + 防抖批量写盘"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from typing import Dict, List, Optional

from utils.json_store import JsonStore
from utils.logger import get_logger

log = get_logger("chat_history")

_DEBOUNCE_SECONDS = 5.0


class _SQLiteChatStore:
    """SQLite repository for the rolling conversation window."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._lock, self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS chat_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS chat_messages ("
                "id TEXT PRIMARY KEY, role TEXT NOT NULL, content TEXT NOT NULL, timestamp TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_messages_timestamp ON chat_messages(timestamp)"
            )

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        return connection

    def load(self, decoder):
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT id, role, content, timestamp FROM chat_messages ORDER BY rowid"
            ).fetchall()
        return decoder([
            {"id": message_id, "role": role, "content": content, "timestamp": timestamp}
            for message_id, role, content, timestamp in rows
        ])

    def legacy_imported(self) -> bool:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM chat_settings WHERE key = 'legacy_imported'"
            ).fetchone()
        return bool(row and row[0] == "1")

    def save(self, snapshot):
        with self._lock, self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS chat_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            connection.execute(
                "INSERT INTO chat_settings(key, value) VALUES ('legacy_imported', '1') "
                "ON CONFLICT(key) DO UPDATE SET value = '1'"
            )
            connection.execute("DELETE FROM chat_messages")
            connection.executemany(
                "INSERT INTO chat_messages(id, role, content, timestamp) VALUES (?, ?, ?, ?)",
                [
                    (str(item["id"]), str(item["role"]), str(item["content"]), str(item["timestamp"]))
                    for item in snapshot
                ],
            )

    def remove(self):
        with self._lock, self._connect() as connection:
            connection.execute("DELETE FROM chat_messages")
        with self._lock, self._connect() as connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")


class ChatHistoryManager:
    def __init__(self, file_path: str = "chat_history.json",
                 max_length: int = 2000, companion=None, legacy_path: Optional[str] = None) -> None:
        self.file_path = file_path
        self.max_length = max_length
        self._companion = companion
        self._legacy_path = legacy_path
        self._sqlite = file_path.lower().endswith((".db", ".sqlite", ".sqlite3"))
        self._store = (
            _SQLiteChatStore(file_path)
            if self._sqlite
            else JsonStore(file_path, list, name="chat_history.json")
        )
        self._lock = threading.Lock()
        self.history: List[dict] = []
        self.stats: Dict[str, Optional[str]] = {"total_messages": 0, "last_updated": None}
        # 防抖写盘状态
        self._dirty = False
        self._pending_snap: Optional[List[dict]] = None
        self._debounce_timer: Optional[threading.Timer] = None
        self.load()

    def load(self) -> None:
        try:
            raw = self._store.load(self._decode)
            if self._sqlite and not raw and self._legacy_path \
                    and not self._store.legacy_imported():
                raw = self._import_legacy(raw)
            with self._lock:
                self.history = raw[-self.max_length:]
                self.stats["total_messages"] = len(self.history)
                self.stats["last_updated"] = (
                    self.history[-1]["timestamp"] if self.history else None
                )
        except Exception:
            with self._lock:
                self.history = []

    def _import_legacy(self, raw):
        if not os.path.isfile(self._legacy_path):
            return raw
        try:
            with open(self._legacy_path, "r", encoding="utf-8") as handle:
                legacy = self._decode(json.load(handle))
            if legacy:
                self._store.save(legacy[-self.max_length:])
                log.info("已将旧版聊天历史导入 SQLite: %s", self._legacy_path)
                return legacy
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            log.warning("旧版聊天历史导入失败: %s", exc)
        return raw

    @staticmethod
    def _decode(raw) -> List[dict]:
        if not isinstance(raw, list):
            raise ValueError("chat history must be a list")
        messages = []
        for message in raw:
            if (not isinstance(message, dict)
                    or not all(k in message for k in ("role", "content", "timestamp"))):
                continue
            # Keep old history files compatible while giving new rows a stable
            # identity for memory extraction across rolling-window crops.
            message = dict(message)
            message.setdefault("id", uuid.uuid4().hex)
            messages.append(message)
        return messages

    def save(self, sync: bool = False) -> None:
        """保存快照；sync=True 立即写盘，否则防抖合并（默认 5s）。"""
        with self._lock:
            snap = list(self.history)
            self.stats["total_messages"] = len(snap)
            self.stats["last_updated"] = (
                time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()) if snap else None
            )
            if sync:
                timer = self._debounce_timer
                self._debounce_timer = None
                self._dirty = False
            else:
                self._pending_snap = snap
                self._dirty = True
                if self._debounce_timer is None:
                    t = threading.Timer(_DEBOUNCE_SECONDS, self._flush_debounced)
                    t.daemon = True
                    t.start()
                    self._debounce_timer = t

        if sync:
            if timer:
                timer.cancel()
            self._write(snap)

    def _flush_debounced(self) -> None:
        with self._lock:
            self._debounce_timer = None
            if not self._dirty:
                return
            self._dirty = False
            snap = self._pending_snap
        self._write(snap)

    def _write(self, snap: Optional[List[dict]]) -> None:
        if snap is None:
            return
        try:
            self._store.save(snap)
        except OSError as e:
            log.warning("保存聊天历史失败: %s", e)

    def add(self, role: str, content: str) -> None:
        with self._lock:
            self.history.append({
                "id": uuid.uuid4().hex,
                "role": role,
                "content": content,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            })
            # max_length 必须在这里也生效：只在 load() 时裁剪的话，
            # 长跑的进程会把整个会话史无界地留在内存并反复整份写盘
            overflow = len(self.history) - self.max_length
            if overflow > 0:
                del self.history[:overflow]
        # 一轮 = 一次 assistant 回复。计数放在这里，桌宠输入条与管理面板
        # 两条路径都会经过，且不会重复计
        if role == "assistant" and self._companion is not None:
            try:
                self._companion.bump("chat_rounds")
            except Exception:
                log.debug("聊天轮数计数失败", exc_info=True)
        self.save()

    def get_context(self, size: int = 100) -> List[dict]:
        with self._lock:
            return list(self.history[-size:])

    def get_all(self) -> List[dict]:
        """Return a consistent snapshot for management/export consumers."""
        with self._lock:
            return list(self.history)

    def clear(self) -> None:
        with self._lock:
            self.history = []
            self.stats["total_messages"] = 0
            self.stats["last_updated"] = None
            timer = self._debounce_timer
            self._debounce_timer = None
            self._dirty = False
            self._pending_snap = None
        if timer:
            timer.cancel()
        try:
            self._store.remove()
        except OSError as e:
            log.warning("清除历史文件失败: %s", e)
            self.save(sync=True)

    def search(self, keyword: str) -> List[dict]:
        kw = keyword.lower()
        with self._lock:
            return [
                m for m in self.history
                if kw in m["content"].lower() or kw in m["timestamp"].lower()
            ]

    def __len__(self) -> int:
        with self._lock:
            return len(self.history)
