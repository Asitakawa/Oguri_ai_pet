from __future__ import annotations

import threading

from core.ai_client import RequestCancelled
from core.assistant_service import ConversationService


class History:
    def __init__(self):
        self.items = []
        self.context_sizes = []

    def get_context(self, size):
        self.context_sizes.append(size)
        return list(self.items[-size:])

    def add(self, role, content):
        self.items.append({"role": role, "content": content})


class AI:
    def __init__(self):
        self.calls = []

    def ask(self, text, with_screenshot, history_context, tools, execute_tool,
            cancel_event=None):
        self.calls.append((text, with_screenshot, history_context, tools, execute_tool,
                           cancel_event))
        return "回答", ""


class Skills:
    def get_tools(self):
        return [{"type": "function"}]

    def execute(self, name, args):
        return "ok"


def test_conversation_service_owns_history_and_context():
    history = History()
    ai = AI()
    service = ConversationService(history, ai, Skills())

    assert service.chat("  你好  ") == "回答"
    assert [m["role"] for m in history.items] == ["user", "assistant"]
    assert ai.calls[0][0] == "你好"
    assert ai.calls[0][1] is False
    assert ai.calls[0][3] == [{"type": "function"}]


def test_cancel_event_is_forwarded():
    event = threading.Event()
    ai = AI()
    ConversationService(History(), ai, Skills()).chat("你好", cancel_event=event)
    assert ai.calls[0][-1] is event


def test_conversation_service_assigns_stable_session_id():
    service = ConversationService(History(), AI(), Skills())
    service.chat("第一句")
    service.chat("第二句")
    assert service.session_id


def test_cancelled_chat_does_not_append_partial_history():
    class CancelledAI:
        def ask(self, *args, **kwargs):
            raise RequestCancelled()

    history = History()
    try:
        ConversationService(history, CancelledAI(), Skills()).chat("你好")
    except RequestCancelled:
        pass
    else:
        raise AssertionError("cancellation should propagate")
    assert history.items == []


def test_empty_text_is_allowed_for_screenshot_only():
    history = History()
    ai = AI()
    service = ConversationService(history, ai, Skills())

    assert service.chat("", with_screenshot=True) == "回答"
    assert history.items == [{"role": "assistant", "content": "回答"}]
    assert ai.calls[0][1] is True


def test_empty_text_without_screenshot_is_rejected():
    service = ConversationService(History(), AI(), Skills())
    try:
        service.chat(" ")
    except ValueError as exc:
        assert str(exc) == "empty message"
    else:
        raise AssertionError("empty conversation should be rejected")
