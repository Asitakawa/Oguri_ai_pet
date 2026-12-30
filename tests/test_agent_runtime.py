from __future__ import annotations

import threading

import pytest

from core.agent_runtime import AgentRuntime, ToolRegistry
from core.ai_client import RequestCancelled


class Tools:
    def get_tools(self):
        return [{"type": "function", "function": {"name": "demo"}}]

    def execute(self, name, arguments):
        return f"{name}:{arguments}"

    def get_skill_detail(self, name):
        return {"name": name, "permission": "local"}


class AI:
    def ask(self, text, with_screenshot, history_context, tools, execute_tool, cancel_event=None):
        assert tools == Tools().get_tools()
        assert execute_tool("demo", "{}") == "demo:{}"
        return "回答", ""


def test_tool_registry_adapts_skill_manager():
    registry = ToolRegistry(Tools())
    assert registry.schemas()[0]["function"]["name"] == "demo"
    assert registry.execute("demo", "{}") == "demo:{}"


def test_runtime_emits_safe_lifecycle_events():
    events = []
    result = AgentRuntime(AI(), Tools(), events.append).ask("你好", history_context=[{"role": "user"}])
    assert result[0] == "回答"
    assert [event.kind for event in events] == [
        "request.started", "tool.started", "tool.completed", "request.completed"
    ]
    assert events[0].request_id == events[1].request_id
    assert events[0].payload["history_size"] == 1
    assert events[0].payload["sessionId"] == ""
    assert events[1].payload == {"name": "demo", "permission": "local", "argument_chars": 2}
    assert events[2].payload["name"] == "demo"
    assert events[2].payload["result_chars"] == len("demo:{}")
    assert events[3].payload["duration_ms"] >= 0


def test_runtime_emits_cancelled_event():
    events = []
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(RequestCancelled):
        AgentRuntime(AI(), Tools(), events.append).ask("你好", cancel_event=cancel)
    assert [event.kind for event in events] == ["request.started", "request.cancelled"]


def test_runtime_does_not_leak_exception_details_to_events():
    events = []

    class BrokenAI:
        def ask(self, *args, **kwargs):
            raise RuntimeError("contains secret prompt")

    with pytest.raises(RuntimeError):
        AgentRuntime(BrokenAI(), Tools(), events.append).ask("你好")
    assert events[-1].kind == "request.failed"
    assert events[-1].payload["error_type"] == "RuntimeError"
    assert events[-1].payload["duration_ms"] >= 0


def test_sensitive_tool_requires_explicit_approval():
    class SensitiveTools(Tools):
        def get_skill_detail(self, name):
            return {"name": name, "permission": "sensitive"}

    registry = ToolRegistry(SensitiveTools())
    assert registry.execute("demo", "{}") == "工具需要确认后才能执行: demo"
    approved = ToolRegistry(SensitiveTools(), approval_checker=lambda name, args, perm: perm == "sensitive")
    assert approved.execute("demo", "{}") == "demo:{}"


def test_runtime_emits_denied_event_for_sensitive_tool():
    class SensitiveAI:
        def ask(self, text, with_screenshot, history_context, tools, execute_tool, cancel_event=None):
            assert execute_tool("demo", "{}") == "工具需要确认后才能执行: demo"
            return "已取消", ""

    class SensitiveTools(Tools):
        def get_skill_detail(self, name):
            return {"name": name, "permission": "sensitive"}

    events = []
    AgentRuntime(SensitiveAI(), SensitiveTools(), events.append).ask("执行")
    assert [event.kind for event in events] == [
        "request.started", "tool.started", "tool.denied", "request.completed"
    ]
    assert events[2].payload == {"name": "demo", "permission": "sensitive", "reason": "approval_required"}


def test_tool_permission_is_recorded_without_arguments():
    class NetworkTools(Tools):
        def get_skill_detail(self, name):
            return {"name": name, "permission": "network"}

    events = []
    AgentRuntime(AI(), NetworkTools(), events.append).ask("你好")
    assert events[1].payload["permission"] == "network"


def test_runtime_keeps_session_id_across_request_events():
    events = []
    AgentRuntime(AI(), Tools(), events.append).ask("你好", session_id="session-1")
    assert events[0].payload["sessionId"] == "session-1"
    assert events[-1].payload["sessionId"] == "session-1"
