"""Agent-local assignment tracking, epoch versioning, and duplicate-claim detection."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class AssignmentRecord:
    """Local ownership record for one task."""

    task_id: str
    owner_id: str | None
    epoch: int = 0
    assigned_tick: int = 0
    progress: float = 0.0
    state: str = "UNASSIGNED"


class AssignmentManager:
    """Maintains an agent's local view of task ownership and flags conflicting claims."""

    def __init__(self, robot_id: str) -> None:
        self.robot_id = robot_id
        self.records: dict[str, AssignmentRecord] = {}
        self.detected_conflicts: list[tuple[int, str, str, str]] = []  # (tick, tid, owner_a, owner_b)

    def ensure(self, task_id: str) -> AssignmentRecord:
        rec = self.records.get(task_id)
        if rec is None:
            rec = AssignmentRecord(task_id=task_id, owner_id=None)
            self.records[task_id] = rec
        return rec

    def set_owner(
        self,
        task_id: str,
        owner_id: str | None,
        tick: int,
        *,
        epoch: int | None = None,
        progress: float | None = None,
        state: str | None = None,
    ) -> AssignmentRecord:
        rec = self.ensure(task_id)
        if epoch is not None and epoch < rec.epoch:
            return rec
        if (
            owner_id is not None
            and rec.owner_id is not None
            and owner_id != rec.owner_id
            and (epoch is None or epoch == rec.epoch)
        ):
            self.detected_conflicts.append((tick, task_id, rec.owner_id, owner_id))
        if epoch is not None:
            rec.epoch = epoch
        rec.owner_id = owner_id
        rec.assigned_tick = tick
        if progress is not None:
            rec.progress = progress
        if state is not None:
            rec.state = state
        return rec

    def get_owned_by_self(self) -> list[str]:
        return sorted(
            tid for tid, rec in self.records.items() if rec.owner_id == self.robot_id
        )

    def owner_map(self) -> dict[str, str | None]:
        return {tid: rec.owner_id for tid, rec in self.records.items()}

    def reset(self) -> None:
        self.records.clear()
        self.detected_conflicts.clear()

