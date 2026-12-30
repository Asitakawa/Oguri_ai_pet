from __future__ import annotations

from core.agent_runtime import AgentEvent, AgentEventBus


def test_event_bus_is_bounded_and_returns_newest_first():
    bus = AgentEventBus(max_events=2)
    bus.emit(AgentEvent("one", "r1", timestamp=1))
    bus.emit(AgentEvent("two", "r2", timestamp=2))
    bus.emit(AgentEvent("three", "r3", timestamp=3))

    assert [event["kind"] for event in bus.recent()] == ["three", "two"]
    assert bus.recent(1)[0]["requestId"] == "r3"
