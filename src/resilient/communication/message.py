"""Immutable message schema for inter-agent communication."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class MessageType(StrEnum):
    """Protocol message types carried by ``CommunicationNetwork``."""

    HEARTBEAT = "HEARTBEAT"
    CBBA_CONSENSUS = "CBBA_CONSENSUS"
    GREEDY_CLAIM = "GREEDY_CLAIM"
    TASK_UPDATE = "TASK_UPDATE"
    TASK_COMPLETED = "TASK_COMPLETED"
    FAILURE_VOTE = "FAILURE_VOTE"
    LEASE_RENEW = "LEASE_RENEW"
    HANDOFF_REQUEST = "HANDOFF_REQUEST"
    HANDOFF_ACK = "HANDOFF_ACK"
    RECONCILE_SYNC = "RECONCILE_SYNC"
    RECONCILE_ACK = "RECONCILE_ACK"


# Priority rank used by priority-aware bandwidth limiting (lower = higher priority).
MESSAGE_PRIORITY: dict[MessageType, int] = {
    MessageType.HEARTBEAT: 0,
    MessageType.RECONCILE_ACK: 1,
    MessageType.HANDOFF_ACK: 1,
    MessageType.RECONCILE_SYNC: 2,
    MessageType.HANDOFF_REQUEST: 2,
    MessageType.FAILURE_VOTE: 3,
    MessageType.LEASE_RENEW: 3,
    MessageType.TASK_COMPLETED: 4,
    MessageType.CBBA_CONSENSUS: 5,
    MessageType.GREEDY_CLAIM: 5,
    MessageType.TASK_UPDATE: 6,
}


# Default approximate payload sizes (bytes) when not explicitly measured.
DEFAULT_MESSAGE_BYTES: dict[MessageType, int] = {
    MessageType.HEARTBEAT: 96,
    MessageType.CBBA_CONSENSUS: 320,
    MessageType.GREEDY_CLAIM: 112,
    MessageType.TASK_UPDATE: 144,
    MessageType.TASK_COMPLETED: 112,
    MessageType.FAILURE_VOTE: 128,
    MessageType.LEASE_RENEW: 96,
    MessageType.HANDOFF_REQUEST: 160,
    MessageType.HANDOFF_ACK: 96,
    MessageType.RECONCILE_SYNC: 384,
    MessageType.RECONCILE_ACK: 192,
}


def _fast_copy(value: Any) -> Any:
    """Fast isolated clone for JSON-like payloads (dicts, lists, scalars, tuples).

    Avoids ``copy.deepcopy`` dispatch overhead on flat consensus/heartbeat dicts
    while still guaranteeing no mutable container is shared across hops.
    """
    t = type(value)
    if t is str or t is int or t is float or t is bool or value is None:
        return value
    if t is dict:
        return {k: _fast_copy(v) for k, v in value.items()}
    if t is list:
        return [_fast_copy(v) for v in value]
    if t is tuple:
        return tuple(_fast_copy(v) for v in value)
    if t is set:
        return {_fast_copy(v) for v in value}
    return copy.deepcopy(value)


@dataclass(frozen=True, slots=True)
class Message:
    """Envelope passed through the simulated communication network.

    ``receiver_id=None`` designates a broadcast message expanded per reachable
    neighbor at send time so link-level loss, latency, and bandwidth apply
    independently per hop.
    """

    msg_id: str
    sender_id: str
    receiver_id: str | None
    msg_type: MessageType
    payload: dict[str, Any]
    send_time: int
    seq_num: int
    size_bytes: int | None = None
    epoch: int = 0
    ttl: int | None = None
    delivery_time: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.sender_id:
            raise ValueError("sender_id must be non-empty")
        if self.send_time < 0:
            raise ValueError(f"send_time must be >= 0, got {self.send_time}")
        if self.delivery_time is not None and self.delivery_time < self.send_time:
            raise ValueError(
                f"delivery_time ({self.delivery_time}) cannot precede send_time ({self.send_time})"
            )
        if self.ttl is not None and self.ttl < 0:
            raise ValueError(f"ttl must be >= 0, got {self.ttl}")
        if self.size_bytes is None:
            object.__setattr__(self, "size_bytes", DEFAULT_MESSAGE_BYTES[self.msg_type])
        elif self.size_bytes <= 0:
            raise ValueError(f"size_bytes must be > 0, got {self.size_bytes}")

    @property
    def priority(self) -> int:
        return MESSAGE_PRIORITY[self.msg_type]

    @property
    def byte_size(self) -> int:
        return self.size_bytes if self.size_bytes is not None else DEFAULT_MESSAGE_BYTES[self.msg_type]

    @property
    def latency(self) -> int | None:
        if self.delivery_time is None:
            return None
        return self.delivery_time - self.send_time

    def with_delivery(self, receiver_id: str, delivery_time: int, msg_id: str | None = None) -> Message:
        """Create a delivered unicast copy with an isolated payload copy."""
        if delivery_time < self.send_time:
            raise ValueError(
                f"Causal violation: delivery_time {delivery_time} < send_time {self.send_time}"
            )
        return Message(
            msg_id=msg_id if msg_id is not None else self.msg_id,
            sender_id=self.sender_id,
            receiver_id=receiver_id,
            msg_type=self.msg_type,
            payload=_fast_copy(self.payload),
            send_time=self.send_time,
            seq_num=self.seq_num,
            size_bytes=self.byte_size,
            epoch=self.epoch,
            ttl=self.ttl,
            delivery_time=delivery_time,
            metadata=_fast_copy(self.metadata) if self.metadata else {},
        )

