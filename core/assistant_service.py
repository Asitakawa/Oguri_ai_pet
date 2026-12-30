"""Application service for user conversations.

Both the Tk input bar and the local management panel use this service so
history, context size, and skill execution stay consistent across entrypoints.
"""
from __future__ import annotations

import threading
import uuid
from typing import Any

from core import config as cfg
from core.agent_runtime import AgentRuntime


class ConversationService:
    def __init__(self, chat_history: Any, ai: Any, skill_manager: Any,
                 runtime: AgentRuntime | None = None) -> None:
        self.chat_history = chat_history
        self.ai = ai
        self.skill_manager = skill_manager
        self.runtime = runtime or AgentRuntime(ai, skill_manager)
        self.session_id = uuid.uuid4().hex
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
            reply, _ = self.runtime.ask(
                text,
                with_screenshot,
                history_context=context,
                cancel_event=cancel_event,
                session_id=self.session_id,
            )
            if text:
                self.chat_history.add("user", text)
            self.chat_history.add("assistant", reply)
            return reply
