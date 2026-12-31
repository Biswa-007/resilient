"""Priority-ordered in-flight message queue and per-robot inbox buffers."""

from __future__ import annotations

import heapq
from collections import defaultdict, deque

from resilient.communication.message import Message


class MessageQueue:
    """Deterministic heap-backed message delivery queue enforcing causal ordering."""

    def __init__(self) -> None:
        self._heap: list[tuple[int, int, Message]] = []
        self._order_counter: int = 0
        self._inboxes: dict[str, deque[Message]] = defaultdict(deque)
        self.expired_ttl_count: int = 0

    def enqueue(self, msg: Message) -> None:
        """Insert a unicast message with assigned ``delivery_time >= send_time``."""
        if msg.receiver_id is None:
            raise ValueError("Only unicast messages may be placed in MessageQueue")
        if msg.delivery_time is None:
            raise ValueError("Message must have delivery_time assigned before enqueue")
        if msg.delivery_time < msg.send_time:
            raise ValueError(
                f"Causal violation: delivery_time {msg.delivery_time} < send_time {msg.send_time}"
            )
        heapq.heappush(self._heap, (msg.delivery_time, self._order_counter, msg))
        self._order_counter += 1

    def pop_due(self, current_tick: int) -> list[Message]:
        """Pop all messages whose ``delivery_time <= current_tick``, dropping expired TTLs."""
        delivered: list[Message] = []
        while self._heap and self._heap[0][0] <= current_tick:
            _, _, msg = heapq.heappop(self._heap)
            if msg.ttl is not None and current_tick - msg.send_time > msg.ttl:
                self.expired_ttl_count += 1
                continue
            delivered.append(msg)
        return delivered

    def deposit_inbox(self, msg: Message) -> None:
        assert msg.receiver_id is not None
        self._inboxes[msg.receiver_id].append(msg)

    def drain_inbox(self, robot_id: str) -> list[Message]:
        q = self._inboxes.get(robot_id)
        if not q:
            return []
        items = list(q)
        q.clear()
        return items

    def drop_inboxes_for(self, robot_id: str) -> int:
        q = self._inboxes.get(robot_id)
        if not q:
            return 0
        count = len(q)
        q.clear()
        return count

    @property
    def in_flight_count(self) -> int:
        return len(self._heap)

    @property
    def bytes_in_flight(self) -> int:
        return sum(msg.byte_size for _, _, msg in self._heap)

    def clear(self) -> None:
        self._heap.clear()
        self._order_counter = 0
        self._inboxes.clear()
        self.expired_ttl_count = 0

