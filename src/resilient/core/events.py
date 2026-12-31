"""Typed simulation event log supporting JSONL export and replay."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class EventType(StrEnum):
    """Canonical event categories emitted during a simulation run."""

    SIM_START = "SIM_START"
    SIM_END = "SIM_END"
    TASK_INJECTED = "TASK_INJECTED"
    TASK_ASSIGNED = "TASK_ASSIGNED"
    TASK_REASSIGNED = "TASK_REASSIGNED"
    TASK_RELEASED = "TASK_RELEASED"
    TASK_STARTED = "TASK_STARTED"
    TASK_COMPLETED = "TASK_COMPLETED"
    TASK_EXPIRED = "TASK_EXPIRED"
    DUPLICATE_ASSIGNMENT = "DUPLICATE_ASSIGNMENT"
    DUPLICATE_COMPLETION = "DUPLICATE_COMPLETION"
    STALE_ASSIGNMENT_YIELDED = "STALE_ASSIGNMENT_YIELDED"
    LEASE_EXPIRED = "LEASE_EXPIRED"
    HANDOFF_REQUESTED = "HANDOFF_REQUESTED"
    HANDOFF_COMPLETED = "HANDOFF_COMPLETED"
    RECONCILIATION_EVENT = "RECONCILIATION_EVENT"
    ROBOT_FAILED = "ROBOT_FAILED"
    ROBOT_RECOVERED = "ROBOT_RECOVERED"
    ROBOT_ISOLATED = "ROBOT_ISOLATED"
    ROBOT_RECONNECTED = "ROBOT_RECONNECTED"
    ROBOT_STATE_CHANGED = "ROBOT_STATE_CHANGED"
    BATTERY_DEPLETED = "BATTERY_DEPLETED"
    PARTITION_CREATED = "PARTITION_CREATED"
    PARTITION_HEALED = "PARTITION_HEALED"
    PACKET_LOSS_CHANGED = "PACKET_LOSS_CHANGED"
    SUSPICION_CHANGED = "SUSPICION_CHANGED"
    MESSAGE_DROPPED = "MESSAGE_DROPPED"


@dataclass(frozen=True, slots=True)
class SimulationEvent:
    """Single immutable timestamped event."""

    tick: int
    seq: int
    event_type: EventType
    entity_id: str | None = None
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "seq": self.seq,
            "event_type": self.event_type.value,
            "entity_id": self.entity_id,
            "data": self.data,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SimulationEvent:
        return cls(
            tick=int(raw["tick"]),
            seq=int(raw["seq"]),
            event_type=EventType(raw["event_type"]),
            entity_id=raw.get("entity_id"),
            data=dict(raw.get("data", {})),
        )


class EventLog:
    """Ordered append-only event recorder with bounded memory option and JSONL I/O."""

    def __init__(self, *, enabled: bool = True, max_events: int | None = None) -> None:
        self.enabled = enabled
        self.max_events = max_events
        self._events: list[SimulationEvent] = []
        self._seq: int = 0
        self.dropped_count: int = 0

    def record(
        self,
        tick: int,
        event_type: EventType,
        entity_id: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> SimulationEvent | None:
        if not self.enabled:
            return None
        ev = SimulationEvent(
            tick=tick,
            seq=self._seq,
            event_type=event_type,
            entity_id=entity_id,
            data=dict(data) if data is not None else {},
        )
        self._seq += 1
        if self.max_events is not None and len(self._events) >= self.max_events:
            self.dropped_count += 1
            return ev
        self._events.append(ev)
        return ev

    @property
    def events(self) -> tuple[SimulationEvent, ...]:
        return tuple(self._events)

    def __len__(self) -> int:
        return len(self._events)

    def by_type(self, event_type: EventType) -> list[SimulationEvent]:
        return [e for e in self._events if e.event_type == event_type]

    def write_jsonl(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for ev in self._events:
                f.write(json.dumps(ev.to_dict()) + "\n")

    @classmethod
    def read_jsonl(cls, path: Path) -> EventLog:
        log = cls(enabled=True)
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped:
                    ev = SimulationEvent.from_dict(json.loads(stripped))
                    log._events.append(ev)
                    log._seq = max(log._seq, ev.seq + 1)
        return log

    def clear(self) -> None:
        self._events.clear()
        self._seq = 0
        self.dropped_count = 0

