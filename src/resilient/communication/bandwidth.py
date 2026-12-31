"""Per-sender per-tick bandwidth limiting with FIFO or priority eviction."""

from __future__ import annotations

from collections.abc import Sequence

from resilient.communication.message import Message


class BandwidthLimiter:
    """Enforces per-robot outbound message and byte budgets per simulation tick."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        max_messages_per_tick: int = 20,
        max_bytes_per_tick: int = 4096,
        policy: str = "priority",
    ) -> None:
        if max_messages_per_tick < 1 or max_bytes_per_tick < 1:
            raise ValueError("Bandwidth budgets must be >= 1")
        if policy not in {"drop_tail", "priority"}:
            raise ValueError(f"Unknown bandwidth policy: {policy}")
        self.enabled = enabled
        self.max_messages_per_tick = max_messages_per_tick
        self.max_bytes_per_tick = max_bytes_per_tick
        self.policy = policy
        self._msgs_used: dict[str, int] = {}
        self._bytes_used: dict[str, int] = {}

    def begin_tick(self) -> None:
        self._msgs_used.clear()
        self._bytes_used.clear()

    def filter_outbound(
        self,
        sender_id: str,
        messages: Sequence[Message],
    ) -> tuple[list[Message], list[Message]]:
        """Split ``messages`` into ``(allowed, dropped_for_bandwidth)``."""
        if not self.enabled:
            return (list(messages), [])

        ordered = list(messages)
        if self.policy == "priority":
            ordered.sort(key=lambda m: (m.priority, m.seq_num, m.msg_id))

        used_m = self._msgs_used.get(sender_id, 0)
        used_b = self._bytes_used.get(sender_id, 0)
        allowed: list[Message] = []
        dropped: list[Message] = []

        for idx, msg in enumerate(ordered):
            b = msg.byte_size
            if used_m + 1 <= self.max_messages_per_tick and used_b + b <= self.max_bytes_per_tick:
                allowed.append(msg)
                used_m += 1
                used_b += b
            elif self.policy == "drop_tail":
                dropped.extend(ordered[idx:])
                break
            else:
                dropped.append(msg)

        self._msgs_used[sender_id] = used_m
        self._bytes_used[sender_id] = used_b
        return (allowed, dropped)

