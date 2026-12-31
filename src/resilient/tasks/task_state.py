"""Task lifecycle states and validated transition rules."""

from __future__ import annotations

from enum import StrEnum


class TaskState(StrEnum):
    """Lifecycle states for a mission task."""

    UNASSIGNED = "UNASSIGNED"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    BLOCKED = "BLOCKED"
    EXPIRED = "EXPIRED"


class InvalidTaskTransitionError(ValueError):
    """Raised when attempting an illegal task state transition."""


ALLOWED_TASK_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.UNASSIGNED: frozenset(
        {
            TaskState.ASSIGNED,
            TaskState.BLOCKED,
            TaskState.EXPIRED,
        }
    ),
    TaskState.ASSIGNED: frozenset(
        {
            TaskState.UNASSIGNED,
            TaskState.ASSIGNED,  # explicit reassignment to a new owner / epoch
            TaskState.IN_PROGRESS,
            TaskState.BLOCKED,
            TaskState.EXPIRED,
        }
    ),
    TaskState.IN_PROGRESS: frozenset(
        {
            TaskState.UNASSIGNED,  # released due to failure/handoff/preemption
            TaskState.ASSIGNED,  # handoff or epoch reassignment
            TaskState.COMPLETED,
            TaskState.BLOCKED,
            TaskState.EXPIRED,
        }
    ),
    TaskState.BLOCKED: frozenset(
        {
            TaskState.UNASSIGNED,
            TaskState.ASSIGNED,
            TaskState.EXPIRED,
        }
    ),
    TaskState.COMPLETED: frozenset(),  # terminal
    TaskState.EXPIRED: frozenset(),  # terminal
}

TERMINAL_TASK_STATES: frozenset[TaskState] = frozenset({TaskState.COMPLETED, TaskState.EXPIRED})


def validate_task_transition(current: TaskState, target: TaskState) -> None:
    """Validate transition ``current -> target`` or raise ``InvalidTaskTransitionError``."""
    if target not in ALLOWED_TASK_TRANSITIONS[current]:
        raise InvalidTaskTransitionError(
            f"Illegal task state transition: {current.value} -> {target.value}"
        )

