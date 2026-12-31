"""Ground-truth simulator task ledger and conflict-audit manager."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from resilient.tasks.task import Task
from resilient.tasks.task_state import TaskState


@dataclass(frozen=True, slots=True)
class CompletionConflict:
    """Recorded when multiple robots claim completion of the same task."""

    task_id: str
    canonical_robot_id: str
    canonical_tick: int
    conflicting_robot_id: str
    conflicting_tick: int
    policy: str


class TaskManager:
    """Simulator-side ground-truth task manager (NEVER exposed directly to agents)."""

    def __init__(
        self,
        tasks: Iterable[Task] = (),
        *,
        duplicate_completion_policy: str = "first_claim_wins",
    ) -> None:
        self._tasks: dict[str, Task] = {}
        self.duplicate_completion_policy = duplicate_completion_policy
        self.completion_conflicts: list[CompletionConflict] = []
        self.reassignment_count: int = 0
        self.duplicate_completion_count: int = 0
        for task in tasks:
            self.add_task(task)

    def add_task(self, task: Task) -> None:
        if task.task_id in self._tasks:
            raise ValueError(f"Duplicate task_id: {task.task_id}")
        self._tasks[task.task_id] = task

    def get(self, task_id: str) -> Task:
        return self._tasks[task_id]

    def __contains__(self, task_id: object) -> bool:
        return task_id in self._tasks

    def __len__(self) -> int:
        return len(self._tasks)

    def all_tasks(self) -> list[Task]:
        return [self._tasks[k] for k in sorted(self._tasks)]

    def snapshot_catalog(self) -> dict[str, Task]:
        """Return isolated clones suitable for initializing agent local knowledge."""
        return {k: v.clone() for k, v in self._tasks.items()}

    def expire_overdue(self, tick: int) -> list[str]:
        """Mark overdue non-terminal tasks as EXPIRED. Returns expired task IDs."""
        expired: list[str] = []
        for task in self._tasks.values():
            if not task.is_terminal and task.deadline is not None and tick > task.deadline:
                task.expire()
                expired.append(task.task_id)
        return sorted(expired)

    def record_assignment(self, task_id: str, robot_id: str, tick: int, epoch: int) -> bool:
        """Mirror ground-truth ownership audit; returns True if this was a reassignment."""
        task = self._tasks[task_id]
        if task.is_terminal:
            return False
        prev_owner = task.owner_id
        if prev_owner == robot_id and task.epoch >= epoch:
            return False
        reassigned = prev_owner is not None and prev_owner != robot_id
        if reassigned:
            self.reassignment_count += 1
        task.assign(robot_id, tick, epoch=max(task.epoch, epoch))
        return reassigned

    def record_completion_claim(
        self,
        task_id: str,
        robot_id: str,
        tick: int,
    ) -> tuple[bool, CompletionConflict | None]:
        """Process a physical task completion by ``robot_id`` at ``tick``.

        Returns ``(is_first_completion, conflict_record_or_none)``.
        Never silently overwrites conflicting completions!
        """
        task = self._tasks[task_id]
        if task.state == TaskState.EXPIRED:
            return (False, None)
        if task.state == TaskState.COMPLETED:
            if task.completed_by == robot_id:
                return (False, None)
            self.duplicate_completion_count += 1
            task.completion_claims.append((robot_id, tick))
            conflict = CompletionConflict(
                task_id=task_id,
                canonical_robot_id=task.completed_by or "",
                canonical_tick=task.completed_at if task.completed_at is not None else tick,
                conflicting_robot_id=robot_id,
                conflicting_tick=tick,
                policy=self.duplicate_completion_policy,
            )
            self.completion_conflicts.append(conflict)
            return (False, conflict)

        if task.owner_id != robot_id or task.state == TaskState.UNASSIGNED:
            if task.owner_id is not None and task.owner_id != robot_id:
                self.reassignment_count += 1
            task.assign(robot_id, tick)
        if task.state == TaskState.ASSIGNED:
            task.start(robot_id, tick)
        task.complete(robot_id, tick)
        return (True, None)

    def completed_tasks(self) -> list[Task]:
        return [t for t in self._tasks.values() if t.state == TaskState.COMPLETED]

    def expired_tasks(self) -> list[Task]:
        return [t for t in self._tasks.values() if t.state == TaskState.EXPIRED]

    def active_tasks(self) -> list[Task]:
        return [t for t in self._tasks.values() if not t.is_terminal]

    def all_non_expired_completed(self) -> bool:
        non_expired = [t for t in self._tasks.values() if t.state != TaskState.EXPIRED]
        if not non_expired:
            return True
        return all(t.state == TaskState.COMPLETED for t in non_expired)

