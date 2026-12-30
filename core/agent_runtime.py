"""Small, observable runtime for one desktop-pet agent request.

The runtime deliberately stays independent from any orchestration framework.
It gives the application a stable boundary for request IDs, cancellation,
tool schemas and lifecycle events.  A future LangGraph workflow can call this
boundary without changing the Tk or management-panel entry points.
"""
from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from core.ai_client import RequestCancelled


@dataclass(frozen=True)
class AgentEvent:
    """A non-sensitive lifecycle event emitted by one agent request."""

    kind: str
    request_id: str
    timestamp: float = field(default_factory=time.time)
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "requestId": self.request_id,
            "timestamp": self.timestamp,
            "payload": dict(self.payload),
        }


class AgentEventBus:
    """Bounded event history with an optional durable store."""

    def __init__(self, max_events: int = 200, store: Any = None) -> None:
        self._max_events = max(1, int(max_events))
        self._events = deque(maxlen=self._max_events)
        self._lock = threading.Lock()
        self._store = store

    def emit(self, event: AgentEvent) -> None:
        with self._lock:
            self._events.append(event)
        if self._store is not None:
            try:
                self._store.append(event)
            except Exception:
                # Disk observability must never break an Agent request.
                return

    def recent(self, limit: int = 50) -> List[dict]:
        if self._store is not None:
            try:
                bounded = max(1, min(self._max_events, int(limit)))
                return self._store.recent(bounded)
            except Exception:
                pass
        with self._lock:
            try:
                bounded = max(1, min(self._max_events, int(limit)))
            except (TypeError, ValueError, OverflowError):
                bounded = min(self._max_events, 50)
            events = list(self._events)[-bounded:]
        return [event.to_dict() for event in reversed(events)]

    def clear(self) -> None:
        with self._lock:
            self._events.clear()
        if self._store is not None:
            try:
                self._store.clear()
            except Exception:
                # Clearing the optional disk trace must not break the UI.
                return


class ToolRegistry:
    """Adapter around the existing skill manager.

    Keeping this adapter small lets built-in skills, isolated user skills and
    future MCP tools share one interface without exposing the pet object to
    the model layer.
    """

    def __init__(self, source: Any) -> None:
        self.source = source

    def schemas(self) -> List[dict]:
        getter = getattr(self.source, "get_tools", None)
        return list(getter() if getter is not None else [])

    def execute(self, name: str, arguments: str) -> str:
        executor = getattr(self.source, "execute", None)
        if executor is None:
            return f"工具不可用: {name}"
        return str(executor(name, arguments))


class AgentRuntime:
    """Run a model request and emit a small, safe lifecycle trace."""

    def __init__(self, ai: Any, tools: Any, event_sink: Optional[Callable[[AgentEvent], None]] = None):
        self.ai = ai
        self.tools = tools if isinstance(tools, ToolRegistry) else ToolRegistry(tools)
        self.event_sink = event_sink

    def ask(self, user_message: str, with_screenshot: bool = False,
            history_context: Optional[List[dict]] = None,
            cancel_event: Optional[threading.Event] = None):
        request_id = uuid.uuid4().hex
        self._emit("request.started", request_id, {
            "with_screenshot": bool(with_screenshot),
            "history_size": len(history_context or []),
        })
        try:
            if cancel_event is not None and cancel_event.is_set():
                raise RequestCancelled()
            ask_kwargs = {
                "history_context": history_context,
                "tools": self.tools.schemas(),
                "execute_tool": self._tool_executor(request_id),
            }
            if cancel_event is not None:
                ask_kwargs["cancel_event"] = cancel_event
            result = self.ai.ask(user_message, with_screenshot, **ask_kwargs)
            self._emit("request.completed", request_id, {
                "reply_chars": len(result[0]) if result and result[0] else 0,
            })
            return result
        except RequestCancelled:
            self._emit("request.cancelled", request_id)
            raise
        except Exception as exc:
            self._emit("request.failed", request_id, {"error_type": type(exc).__name__})
            raise

    def _tool_executor(self, request_id: str) -> Callable[[str, str], str]:
        """Wrap tool execution with a redacted lifecycle trace."""
        def execute(name: str, arguments: str) -> str:
            started = time.perf_counter()
            self._emit("tool.started", request_id, {
                "name": str(name),
                "argument_chars": len(arguments) if isinstance(arguments, str) else 0,
            })
            try:
                result = self.tools.execute(name, arguments)
            except Exception as exc:
                self._emit("tool.failed", request_id, {
                    "name": str(name),
                    "error_type": type(exc).__name__,
                })
                raise
            self._emit("tool.completed", request_id, {
                "name": str(name),
                "result_chars": len(result),
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            })
            return result

        return execute

    def _emit(self, kind: str, request_id: str, payload: Optional[Dict[str, Any]] = None) -> None:
        if self.event_sink is None:
            return
        try:
            self.event_sink(AgentEvent(kind, request_id, payload=payload or {}))
        except Exception:
            # Observability must never break a user request.
            return
