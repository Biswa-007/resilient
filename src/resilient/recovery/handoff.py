"""Explicit two-phase message-based task handoff protocol."""

from __future__ import annotations

from dataclasses import dataclass

from resilient.communication.message import Message, MessageType


@dataclass(slots=True)
class PendingHandoff:
    task_id: str
    target_id: str
    epoch: int
    progress: float
    requested_tick: int


class HandoffProtocol:
    """Manages graceful task transfers (e.g., low-battery or degraded robots)."""

    def __init__(self, *, enabled: bool = True, timeout_ticks: int = 15) -> None:
        self.enabled = enabled
        self.timeout_ticks = timeout_ticks
        self.pending: dict[str, PendingHandoff] = {}  # task_id -> PendingHandoff

    def create_request(
        self,
        *,
        sender_id: str,
        target_id: str,
        task_id: str,
        epoch: int,
        progress: float,
        tick: int,
        seq_num: int,
    ) -> Message:
        self.pending[task_id] = PendingHandoff(
            task_id=task_id,
            target_id=target_id,
            epoch=epoch,
            progress=progress,
            requested_tick=tick,
        )
        return Message(
            msg_id=f"{sender_id}:ho:{seq_num}",
            sender_id=sender_id,
            receiver_id=target_id,
            msg_type=MessageType.HANDOFF_REQUEST,
            payload={
                "task_id": task_id,
                "epoch": epoch,
                "progress": progress,
            },
            send_time=tick,
            seq_num=seq_num,
            epoch=epoch,
        )

    def create_ack(
        self,
        *,
        sender_id: str,
        requester_id: str,
        task_id: str,
        epoch: int,
        accepted: bool,
        tick: int,
        seq_num: int,
    ) -> Message:
        return Message(
            msg_id=f"{sender_id}:hoack:{seq_num}",
            sender_id=sender_id,
            receiver_id=requester_id,
            msg_type=MessageType.HANDOFF_ACK,
            payload={
                "task_id": task_id,
                "epoch": epoch,
                "accepted": accepted,
            },
            send_time=tick,
            seq_num=seq_num,
            epoch=epoch,
        )

    def consume_ack(self, msg: Message) -> tuple[str, bool, int, float] | None:
        """Consume a ``HANDOFF_ACK`` matching a pending handoff.

        Returns ``(task_id, accepted, epoch, progress)`` or ``None`` if stale/unknown.
        """
        task_id = str(msg.payload.get("task_id", ""))
        pending = self.pending.get(task_id)
        if pending is None:
            return None
        if msg.sender_id != pending.target_id or int(msg.payload.get("epoch", -1)) != pending.epoch:
            return None
        self.pending.pop(task_id, None)
        accepted = bool(msg.payload.get("accepted", False))
        return (task_id, accepted, pending.epoch, pending.progress)

    def expire_timed_out(self, current_tick: int) -> list[str]:
        expired = [
            tid
            for tid, ph in self.pending.items()
            if current_tick - ph.requested_tick >= self.timeout_ticks
        ]
        for tid in expired:
            self.pending.pop(tid, None)
        return expired

    def reset(self) -> None:
        self.pending.clear()

