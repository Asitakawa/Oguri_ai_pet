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
