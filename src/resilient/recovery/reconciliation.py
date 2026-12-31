"""Deterministic post-reconnection state reconciliation engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from resilient.communication.message import Message, MessageType
from resilient.tasks.task import Task
from resilient.tasks.task_state import TaskState


@dataclass(frozen=True, slots=True)
class TaskReconcileEntry:
    """Compact serializable summary of one task sent in ``RECONCILE_SYNC``."""

    task_id: str
    state: str
    owner_id: str | None
    epoch: int
    progress: float
    assigned_at: int | None
    completed_by: str | None
    completed_at: int | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "state": self.state,
            "owner_id": self.owner_id,
            "epoch": self.epoch,
            "progress": self.progress,
            "assigned_at": self.assigned_at,
            "completed_by": self.completed_by,
            "completed_at": self.completed_at,
        }

    @classmethod
    def from_task(cls, task: Task) -> TaskReconcileEntry:
        return cls(
            task_id=task.task_id,
            state=task.state.value,
            owner_id=task.owner_id,
            epoch=task.epoch,
            progress=task.progress,
            assigned_at=task.assigned_at,
            completed_by=task.completed_by,
            completed_at=task.completed_at,
        )

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> TaskReconcileEntry:
        return cls(
            task_id=str(raw["task_id"]),
            state=str(raw["state"]),
            owner_id=raw.get("owner_id"),
            epoch=int(raw.get("epoch", 0)),
            progress=float(raw.get("progress", 0.0)),
            assigned_at=raw.get("assigned_at"),
            completed_by=raw.get("completed_by"),
            completed_at=raw.get("completed_at"),
        )


@dataclass(frozen=True, slots=True)
class ReconciliationOutcome:
    """Deterministic resolution result between local and remote view of one task."""

    task_id: str
    winner: str  # "local", "remote", "equal"
    action: str  # "keep", "adopt_remote", "yield_stale", "record_completed", "conflict_both_completed"
    winning_owner: str | None
    winning_epoch: int
    winning_progress: float
    winning_state: str
    completed_by: str | None = None
    completed_at: int | None = None


def resolve_task_conflict(
    local: TaskReconcileEntry,
    remote: TaskReconcileEntry,
) -> ReconciliationOutcome:
    """Apply explicit deterministic reconciliation rules documented in ARCHITECTURE.md.

    Priority order:
    1. Terminal ``COMPLETED`` / ``EXPIRED`` dominates active states.
       If BOTH report ``COMPLETED`` by different robots, keep earlier
       ``(completed_at, completed_by)`` as canonical and flag ``conflict_both_completed``.
    2. Higher ``epoch`` wins for active ownership.
    3. Same epoch: higher ``progress`` wins; then earlier ``assigned_at``;
       then lexicographically smaller ``owner_id``.
    """
    tid = local.task_id
    local_done = local.state == TaskState.COMPLETED.value
    remote_done = remote.state == TaskState.COMPLETED.value

    if local_done and remote_done:
        l_key = (local.completed_at if local.completed_at is not None else 10**9, local.completed_by or "")
        r_key = (remote.completed_at if remote.completed_at is not None else 10**9, remote.completed_by or "")
        if local.completed_by != remote.completed_by:
            winner_entry = local if l_key <= r_key else remote
            winner = "local" if l_key <= r_key else "remote"
            return ReconciliationOutcome(
                task_id=tid,
                winner=winner,
                action="conflict_both_completed",
                winning_owner=winner_entry.completed_by,
                winning_epoch=max(local.epoch, remote.epoch),
                winning_progress=winner_entry.progress,
                winning_state=TaskState.COMPLETED.value,
                completed_by=winner_entry.completed_by,
                completed_at=winner_entry.completed_at,
            )
        return ReconciliationOutcome(
            task_id=tid,
            winner="equal",
            action="keep",
            winning_owner=local.completed_by,
            winning_epoch=max(local.epoch, remote.epoch),
            winning_progress=local.progress,
            winning_state=TaskState.COMPLETED.value,
            completed_by=local.completed_by,
            completed_at=local.completed_at,
        )

    if remote_done and not local_done:
        return ReconciliationOutcome(
            task_id=tid,
            winner="remote",
            action="record_completed",
            winning_owner=remote.completed_by,
            winning_epoch=max(local.epoch, remote.epoch),
            winning_progress=remote.progress,
            winning_state=TaskState.COMPLETED.value,
            completed_by=remote.completed_by,
            completed_at=remote.completed_at,
        )

    if local_done and not remote_done:
        return ReconciliationOutcome(
            task_id=tid,
            winner="local",
            action="keep",
            winning_owner=local.completed_by,
            winning_epoch=max(local.epoch, remote.epoch),
            winning_progress=local.progress,
            winning_state=TaskState.COMPLETED.value,
            completed_by=local.completed_by,
            completed_at=local.completed_at,
        )

    if remote.state == TaskState.EXPIRED.value and local.state != TaskState.EXPIRED.value:
        return ReconciliationOutcome(
            task_id=tid,
            winner="remote",
            action="adopt_remote",
            winning_owner=None,
            winning_epoch=max(local.epoch, remote.epoch),
            winning_progress=local.progress,
            winning_state=TaskState.EXPIRED.value,
        )

    if local.state == TaskState.EXPIRED.value:
        return ReconciliationOutcome(
            task_id=tid,
            winner="local",
            action="keep",
            winning_owner=None,
            winning_epoch=max(local.epoch, remote.epoch),
            winning_progress=local.progress,
            winning_state=TaskState.EXPIRED.value,
        )

    # Both active (UNASSIGNED / ASSIGNED / IN_PROGRESS / BLOCKED)
    if remote.epoch > local.epoch:
        action = "yield_stale" if (local.owner_id is not None and local.owner_id != remote.owner_id) else "adopt_remote"
        return ReconciliationOutcome(
            task_id=tid,
            winner="remote",
            action=action,
            winning_owner=remote.owner_id,
            winning_epoch=remote.epoch,
            winning_progress=max(local.progress, remote.progress) if remote.owner_id == local.owner_id else remote.progress,
            winning_state=remote.state,
        )
    if local.epoch > remote.epoch:
        return ReconciliationOutcome(
            task_id=tid,
            winner="local",
            action="keep",
            winning_owner=local.owner_id,
            winning_epoch=local.epoch,
            winning_progress=local.progress,
            winning_state=local.state,
        )

    # Same epoch: prefer assigned over unassigned, higher progress, earlier assign, smaller owner_id
    if remote.owner_id is not None and local.owner_id is None:
        return ReconciliationOutcome(
            task_id=tid,
            winner="remote",
            action="adopt_remote",
            winning_owner=remote.owner_id,
            winning_epoch=remote.epoch,
            winning_progress=remote.progress,
            winning_state=remote.state,
        )
    if local.owner_id is not None and remote.owner_id is None:
        return ReconciliationOutcome(
            task_id=tid,
            winner="local",
            action="keep",
            winning_owner=local.owner_id,
            winning_epoch=local.epoch,
            winning_progress=local.progress,
            winning_state=local.state,
        )
    if local.owner_id == remote.owner_id:
        if remote.progress > local.progress + 1e-9:
            return ReconciliationOutcome(
                task_id=tid,
                winner="remote",
                action="adopt_remote",
                winning_owner=remote.owner_id,
                winning_epoch=remote.epoch,
                winning_progress=remote.progress,
                winning_state=remote.state,
            )
        return ReconciliationOutcome(
            task_id=tid,
            winner="local",
            action="keep",
            winning_owner=local.owner_id,
            winning_epoch=local.epoch,
            winning_progress=local.progress,
            winning_state=local.state,
        )

    # Different non-None owners at same epoch!
    l_rank = (-local.progress, local.assigned_at if local.assigned_at is not None else 10**9, local.owner_id or "")
    r_rank = (-remote.progress, remote.assigned_at if remote.assigned_at is not None else 10**9, remote.owner_id or "")
    if r_rank < l_rank:
        return ReconciliationOutcome(
            task_id=tid,
            winner="remote",
            action="yield_stale",
            winning_owner=remote.owner_id,
            winning_epoch=remote.epoch,
            winning_progress=remote.progress,
            winning_state=remote.state,
        )
    return ReconciliationOutcome(
        task_id=tid,
        winner="local",
        action="keep",
        winning_owner=local.owner_id,
        winning_epoch=local.epoch,
        winning_progress=local.progress,
        winning_state=local.state,
    )


class ReconciliationEngine:
    """Builds and processes ``RECONCILE_SYNC`` / ``RECONCILE_ACK`` snapshots."""

    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = enabled

    def build_sync_message(
        self,
        *,
        sender_id: str,
        receiver_id: str | None,
        tasks: dict[str, Task],
        tick: int,
        seq_num: int,
        is_ack: bool = False,
    ) -> Message:
        # Compact payload: send only tasks that are non-UNASSIGNED or have epoch > 0
        entries = [
            TaskReconcileEntry.from_task(t).to_dict()
            for t in tasks.values()
            if t.state != TaskState.UNASSIGNED or t.epoch > 0 or t.progress > 0.0
        ]
        size = max(128, 64 + 48 * len(entries))
        return Message(
            msg_id=f"{sender_id}:rec:{seq_num}",
            sender_id=sender_id,
            receiver_id=receiver_id,
            msg_type=MessageType.RECONCILE_ACK if is_ack else MessageType.RECONCILE_SYNC,
            payload={"entries": entries},
            send_time=tick,
            seq_num=seq_num,
            size_bytes=size,
        )

    def reconcile_payload(
        self,
        local_tasks: dict[str, Task],
        msg: Message,
    ) -> list[ReconciliationOutcome]:
        """Compare incoming entries against local tasks and return resolution outcomes."""
        if not self.enabled:
            return []
        outcomes: list[ReconciliationOutcome] = []
        for raw in msg.payload.get("entries", []):
            remote = TaskReconcileEntry.from_dict(raw)
            local_task = local_tasks.get(remote.task_id)
            if local_task is None:
                continue
            local_entry = TaskReconcileEntry.from_task(local_task)
            outcome = resolve_task_conflict(local_entry, remote)
            outcomes.append(outcome)
        return outcomes

