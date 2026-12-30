"""Application service for user conversations.

Both the Tk input bar and the local management panel use this service so
history, context size, and skill execution stay consistent across entrypoints.
"""
from __future__ import annotations

import threading
from typing import Any

from core import config as cfg


class ConversationService:
    def __init__(self, chat_history: Any, ai: Any, skill_manager: Any) -> None:
        self.chat_history = chat_history
        self.ai = ai
        self.skill_manager = skill_manager
        self._lock = threading.Lock()

    def chat(self, user_message: str, *, with_screenshot: bool = False,
             cancel_event: threading.Event | None = None) -> str:
        text = (user_message or "").strip()
        if not text and not with_screenshot:
            raise ValueError("empty message")

        # Serializing conversations keeps context ordering deterministic when
        # the UI and HTTP panel are used at the same time.
        with self._lock:
            context = self.chat_history.get_context(cfg.MEMORY_CONTEXT_SIZE)
            if text:
                self.chat_history.add("user", text)
            reply, _ = self.ai.ask(
                text,
                with_screenshot,
                history_context=context,
                tools=self.skill_manager.get_tools(),
                execute_tool=self.skill_manager.execute,
                cancel_event=cancel_event,
            )
            self.chat_history.add("assistant", reply)
            return reply
