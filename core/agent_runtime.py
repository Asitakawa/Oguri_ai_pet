"""Small, observable runtime for one desktop-pet agent request.

The runtime deliberately stays independent from any orchestration framework.
It gives the application a stable boundary for request IDs, cancellation,
tool schemas and lifecycle events.  A future LangGraph workflow can call this
boundary without changing the Tk or management-panel entry points.
"""
from __future__ import annotations

import inspect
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
        self._subscribers = set()

    def emit(self, event: AgentEvent) -> None:
        with self._lock:
            self._events.append(event)
        if self._store is not None:
            try:
                self._store.append(event)
            except Exception:
                # Disk observability must never break an Agent request.
                pass
        with self._lock:
            subscribers = tuple(self._subscribers)
        for callback in subscribers:
            try:
                callback(event)
            except Exception:
                # A disconnected dashboard must never break an Agent request.
                continue

    def subscribe(self, callback: Callable[[AgentEvent], None]) -> Callable[[], None]:
        with self._lock:
            self._subscribers.add(callback)

        def unsubscribe() -> None:
            with self._lock:
                self._subscribers.discard(callback)

        return unsubscribe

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

    def recent_requests(self, limit: int = 20) -> List[dict]:
        if self._store is not None:
            try:
                return self._store.recent_requests(limit)
            except Exception:
                pass
        with self._lock:
            events = [event.to_dict() for event in self._events]
        grouped = {}
        for event in events:
            request_id = event["requestId"]
            item = grouped.setdefault(request_id, {
                "requestId": request_id,
                "sessionId": "",
                "startedAt": event["timestamp"],
                "updatedAt": event["timestamp"],
                "status": "running",
                "events": [],
            })
            item["startedAt"] = min(item["startedAt"], event["timestamp"])
            item["updatedAt"] = max(item["updatedAt"], event["timestamp"])
            if event["kind"] == "request.started":
                item["sessionId"] = str(event.get("payload", {}).get("sessionId") or "")
            item["events"].append(event)
            if event["kind"] == "request.completed":
                item["status"] = "completed"
            elif event["kind"] == "request.failed":
                item["status"] = "failed"
            elif event["kind"] == "request.cancelled":
                item["status"] = "cancelled"
        try:
            bounded = max(1, min(100, int(limit)))
        except (TypeError, ValueError, OverflowError):
            bounded = 20
        return sorted(grouped.values(), key=lambda item: item["updatedAt"], reverse=True)[:bounded]


class ToolRegistry:
    """Adapter around the existing skill manager.

    Keeping this adapter small lets built-in skills, isolated user skills and
    future MCP tools share one interface without exposing the pet object to
    the model layer.
    """

    def __init__(self, source: Any, approval_checker: Optional[Callable[..., bool]] = None) -> None:
        self.source = source
        self.approval_checker = approval_checker

    def schemas(self) -> List[dict]:
        getter = getattr(self.source, "get_tools", None)
        return list(getter() if getter is not None else [])

    def execute(self, name: str, arguments: str, approved: Optional[bool] = None) -> str:
        permission = self.permission_for(name)
        if approved is None:
            approved = self.approval_granted(name, arguments, permission)
        if permission in {"desktop", "sensitive"} and not approved:
            return f"工具需要确认后才能执行: {name}"
        executor = getattr(self.source, "execute", None)
        if executor is None:
            return f"工具不可用: {name}"
        if permission in {"desktop", "sensitive"}:
            try:
                if "approved" in inspect.signature(executor).parameters:
                    return str(executor(name, arguments, approved=True))
            except (TypeError, ValueError):
                pass
        return str(executor(name, arguments))

    def approval_granted(self, name: str, arguments: str, permission: Optional[str] = None) -> bool:
        permission = permission or self.permission_for(name)
        return permission not in {"desktop", "sensitive"} or self._approved(name, arguments, permission)

    def permission_for(self, name: str) -> str:
        """Read a skill's declared permission without importing user code."""
        detail_getter = getattr(self.source, "get_skill_detail", None)
        if detail_getter is not None:
            try:
                detail = detail_getter(name) or {}
                permission = str(detail.get("permission") or "local")
                if permission in {"local", "network", "desktop", "sensitive"}:
                    return permission
            except Exception:
                pass
        return "local"

    def _approved(self, name: str, arguments: str, permission: str) -> bool:
        checker = self.approval_checker
        if checker is None:
            return False
        try:
            return bool(checker(name, arguments, permission))
        except TypeError:
            # Keep simple two-argument callbacks convenient for embedders.
            try:
                return bool(checker(name, arguments))
            except Exception:
                return False
        except Exception:
            return False


class AgentRuntime:
    """Run a model request and emit a small, safe lifecycle trace."""

    def __init__(self, ai: Any, tools: Any, event_sink: Optional[Callable[[AgentEvent], None]] = None):
        self.ai = ai
        self.tools = tools if isinstance(tools, ToolRegistry) else ToolRegistry(tools)
        self.event_sink = event_sink

    def ask(self, user_message: str, with_screenshot: bool = False,
            history_context: Optional[List[dict]] = None,
            cancel_event: Optional[threading.Event] = None,
            session_id: Optional[str] = None):
        request_id = uuid.uuid4().hex
        started = time.perf_counter()
        self._emit("request.started", request_id, {
            "sessionId": session_id or "",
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
                "sessionId": session_id or "",
                "reply_chars": len(result[0]) if result and result[0] else 0,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            })
            return result
        except RequestCancelled:
            self._emit("request.cancelled", request_id, {
                "sessionId": session_id or "",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            })
            raise
        except Exception as exc:
            self._emit("request.failed", request_id, {
                "sessionId": session_id or "",
                "error_type": type(exc).__name__,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            })
            raise

    def _tool_executor(self, request_id: str) -> Callable[[str, str], str]:
        """Wrap tool execution with a redacted lifecycle trace."""
        def execute(name: str, arguments: str) -> str:
            started = time.perf_counter()
            permission = self.tools.permission_for(name)
            self._emit("tool.started", request_id, {
                "name": str(name),
                "permission": permission,
                "argument_chars": len(arguments) if isinstance(arguments, str) else 0,
            })
            approved = self.tools.approval_granted(name, arguments, permission)
            if not approved:
                self._emit("tool.denied", request_id, {
                    "name": str(name),
                    "permission": permission,
                    "reason": "approval_required",
                })
                return f"工具需要确认后才能执行: {name}"
            try:
                result = self.tools.execute(name, arguments, approved=approved)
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
