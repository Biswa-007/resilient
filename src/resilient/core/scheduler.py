"""Deterministic discrete-time scheduler for fault, network, and task injection events."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from resilient.core.configuration import FaultEventSpec


class DiscreteScheduler:
    """Maintains tick-indexed scheduled events in deterministic insertion order."""

    def __init__(self, events: Iterable[FaultEventSpec] = ()) -> None:
        self._by_tick: dict[int, list[FaultEventSpec]] = defaultdict(list)
        for ev in events:
            self._by_tick[ev.tick].append(ev)

    def events_at(self, tick: int) -> list[FaultEventSpec]:
        return list(self._by_tick.get(tick, ()))

    def all_ticks(self) -> list[int]:
        return sorted(self._by_tick)

    def add(self, event: FaultEventSpec) -> None:
        self._by_tick[event.tick].append(event)

