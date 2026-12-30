from __future__ import annotations

from core.agent_event_store import AgentEventStore
from core.agent_runtime import AgentEvent, AgentEventBus


def test_event_bus_is_bounded_and_returns_newest_first():
    bus = AgentEventBus(max_events=2)
    bus.emit(AgentEvent("one", "r1", timestamp=1))
    bus.emit(AgentEvent("two", "r2", timestamp=2))
    bus.emit(AgentEvent("three", "r3", timestamp=3))

    assert [event["kind"] for event in bus.recent()] == ["three", "two"]
    assert bus.recent(1)[0]["requestId"] == "r3"


def test_event_store_persists_and_prunes_events(tmp_path):
    store = AgentEventStore(str(tmp_path / "events.db"), max_events=2)
    bus = AgentEventBus(max_events=2, store=store)
    bus.emit(AgentEvent("one", "r1", timestamp=1))
    bus.emit(AgentEvent("two", "r2", timestamp=2, payload={"safe": True}))
    bus.emit(AgentEvent("three", "r3", timestamp=3))

    reopened = AgentEventStore(str(tmp_path / "events.db"), max_events=2)
    events = reopened.recent()
    assert [event["kind"] for event in events] == ["three", "two"]
    assert events[1]["payload"] == {"safe": True}


def test_event_store_prunes_existing_rows_when_reopened_with_smaller_limit(tmp_path):
    path = tmp_path / "nested" / "events.db"
    store = AgentEventStore(str(path), max_events=5)
    for index in range(5):
        store.append(AgentEvent(str(index), f"r{index}", timestamp=index))

    reopened = AgentEventStore(str(path), max_events=2)
    assert [event["kind"] for event in reopened.recent(99)] == ["4", "3"]


def test_event_bus_caps_persistent_store_reads_to_bus_limit(tmp_path):
    store = AgentEventStore(str(tmp_path / "events.db"), max_events=10)
    bus = AgentEventBus(max_events=2, store=store)
    for index in range(4):
        bus.emit(AgentEvent(str(index), f"r{index}", timestamp=index))

    assert [event["kind"] for event in bus.recent(10)] == ["3", "2"]


def test_event_bus_notifies_and_unsubscribes_listeners():
    bus = AgentEventBus()
    received = []
    unsubscribe = bus.subscribe(received.append)
    bus.emit(AgentEvent("request.started", "r1"))
    unsubscribe()
    bus.emit(AgentEvent("request.completed", "r1"))
    assert [event.kind for event in received] == ["request.started"]


def test_event_bus_still_notifies_when_persistence_fails():
    class BrokenStore:
        def append(self, event):
            raise OSError("disk full")

    received = []
    bus = AgentEventBus(store=BrokenStore())
    bus.subscribe(received.append)
    bus.emit(AgentEvent("request.started", "r1"))
    assert [event.kind for event in received] == ["request.started"]
    assert bus.recent()[0]["kind"] == "request.started"


def test_event_store_clear_removes_persisted_events(tmp_path):
    store = AgentEventStore(str(tmp_path / "events.db"))
    store.append(AgentEvent("request.started", "r1"))
    store.clear()
    assert store.recent() == []


def test_event_store_groups_request_timeline(tmp_path):
    store = AgentEventStore(str(tmp_path / "events.db"))
    store.append(AgentEvent("request.started", "r1", timestamp=1, payload={"sessionId": "s1"}))
    store.append(AgentEvent("tool.started", "r1", timestamp=2, payload={"name": "weather"}))
    store.append(AgentEvent("request.completed", "r1", timestamp=3))
    requests = store.recent_requests()
    assert requests[0]["requestId"] == "r1"
    assert requests[0]["sessionId"] == "s1"
    assert requests[0]["status"] == "completed"
    assert [event["kind"] for event in requests[0]["events"]] == [
        "request.started", "tool.started", "request.completed"
    ]
