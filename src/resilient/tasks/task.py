"""Task data model with validated lifecycle and versioned ownership."""

from __future__ import annotations

from dataclasses import dataclass, field

from resilient.environment.obstacles import Point2D
from resilient.tasks.task_state import (
    TERMINAL_TASK_STATES,
    InvalidTaskTransitionError,
    TaskState,
    validate_task_transition,
)


@dataclass(slots=True)
class Task:
    """Mission task with validated lifecycle transitions and ownership epoch."""

    task_id: str
    position: Point2D
    priority: float = 1.0
    execution_cost: float = 10.0
    required_capabilities: frozenset[str] = field(default_factory=frozenset)
    estimated_duration: float = 10.0
    deadline: int | None = None
    zone_id: str | None = None
    release_time: int = 0

    owner_id: str | None = None
    state: TaskState = TaskState.UNASSIGNED
    progress: float = 0.0
    epoch: int = 0
    assigned_at: int | None = None
    started_at: int | None = None
    completed_at: int | None = None
    completed_by: str | None = None
    lease_expiry: int | None = None
    completion_claims: list[tuple[str, int]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.task_id:
            raise ValueError("task_id must be non-empty")
        if self.priority <= 0.0:
            raise ValueError(f"Task priority must be > 0, got {self.priority}")
        if self.execution_cost <= 0.0:
            raise ValueError(f"Task execution_cost must be > 0, got {self.execution_cost}")
        if self.estimated_duration <= 0.0:
            raise ValueError(
                f"Task estimated_duration must be > 0, got {self.estimated_duration}"
            )
        if self.deadline is not None and self.deadline < self.release_time:
            raise ValueError(
                f"Task deadline ({self.deadline}) cannot precede release_time ({self.release_time})"
            )

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_TASK_STATES

    @property
    def progress_fraction(self) -> float:
        return min(1.0, max(0.0, self.progress / self.execution_cost))

    def transition_to(self, new_state: TaskState) -> None:
        """Apply a validated state transition."""
        validate_task_transition(self.state, new_state)
        self.state = new_state

    def assign(
        self,
        robot_id: str,
        tick: int,
        *,
        epoch: int | None = None,
        lease_expiry: int | None = None,
        reset_progress: bool = False,
    ) -> None:
        """Assign or explicitly reassign task to ``robot_id``."""
        if not robot_id:
            raise ValueError("robot_id must be non-empty")
        validate_task_transition(self.state, TaskState.ASSIGNED)
        if epoch is not None:
            if epoch < self.epoch:
                raise InvalidTaskTransitionError(
                    f"Cannot assign task {self.task_id} with stale epoch {epoch} < {self.epoch}"
                )
            self.epoch = epoch
        elif self.owner_id is not None and self.owner_id != robot_id:
            self.epoch += 1
        self.owner_id = robot_id
        self.state = TaskState.ASSIGNED
        self.assigned_at = tick
        self.lease_expiry = lease_expiry
        if reset_progress:
            self.progress = 0.0
            self.started_at = None

    def start(self, robot_id: str, tick: int) -> None:
        """Mark task IN_PROGRESS by its owner."""
        if self.owner_id != robot_id:
            raise InvalidTaskTransitionError(
                f"Robot {robot_id} cannot start task {self.task_id} owned by {self.owner_id}"
            )
        if self.state == TaskState.IN_PROGRESS:
            return
        validate_task_transition(self.state, TaskState.IN_PROGRESS)
        self.state = TaskState.IN_PROGRESS
        if self.started_at is None:
            self.started_at = tick

    def advance(self, work_units: float, robot_id: str, tick: int) -> bool:
        """Add execution work. Returns True if this call completed the task."""
        if work_units < 0.0:
            raise ValueError(f"work_units must be >= 0, got {work_units}")
        if self.state == TaskState.COMPLETED:
            return False
        if self.state == TaskState.EXPIRED:
            raise InvalidTaskTransitionError(f"Cannot work on expired task {self.task_id}")
        if self.owner_id != robot_id:
            raise InvalidTaskTransitionError(
                f"Robot {robot_id} cannot advance task {self.task_id} owned by {self.owner_id}"
            )
        if self.state == TaskState.ASSIGNED:
            self.start(robot_id, tick)
        if self.state != TaskState.IN_PROGRESS:
            raise InvalidTaskTransitionError(
                f"Cannot advance task {self.task_id} in state {self.state.value}"
            )
        self.progress = min(self.execution_cost, self.progress + work_units)
        if self.progress >= self.execution_cost - 1e-9:
            self.complete(robot_id, tick)
            return True
        return False

    def complete(self, robot_id: str, tick: int) -> None:
        """Transition task to COMPLETED."""
        validate_task_transition(self.state, TaskState.COMPLETED)
        self.state = TaskState.COMPLETED
        self.progress = self.execution_cost
        self.owner_id = robot_id
        self.completed_by = robot_id
        self.completed_at = tick
        self.lease_expiry = None
        self.completion_claims.append((robot_id, tick))

    def release(self, *, bump_epoch: bool = True, reset_progress: bool = False) -> None:
        """Release ownership and return task to UNASSIGNED."""
        validate_task_transition(self.state, TaskState.UNASSIGNED)
        self.state = TaskState.UNASSIGNED
        self.owner_id = None
        self.assigned_at = None
        self.lease_expiry = None
        if bump_epoch:
            self.epoch += 1
        if reset_progress:
            self.progress = 0.0
            self.started_at = None

    def block(self) -> None:
        """Mark task BLOCKED."""
        validate_task_transition(self.state, TaskState.BLOCKED)
        self.state = TaskState.BLOCKED

    def expire(self) -> None:
        """Mark task EXPIRED."""
        validate_task_transition(self.state, TaskState.EXPIRED)
        self.state = TaskState.EXPIRED
        self.lease_expiry = None

    def clone(self) -> Task:
        """Return an isolated copy so agents never share mutable Task objects."""
        return Task(
            task_id=self.task_id,
            position=self.position,
            priority=self.priority,
            execution_cost=self.execution_cost,
            required_capabilities=frozenset(self.required_capabilities),
            estimated_duration=self.estimated_duration,
            deadline=self.deadline,
            zone_id=self.zone_id,
            release_time=self.release_time,
            owner_id=self.owner_id,
            state=self.state,
            progress=self.progress,
            epoch=self.epoch,
            assigned_at=self.assigned_at,
            started_at=self.started_at,
            completed_at=self.completed_at,
            completed_by=self.completed_by,
            lease_expiry=self.lease_expiry,
            completion_claims=list(self.completion_claims),
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "position": list(self.position),
            "priority": self.priority,
            "execution_cost": self.execution_cost,
            "required_capabilities": sorted(self.required_capabilities),
            "estimated_duration": self.estimated_duration,
            "deadline": self.deadline,
            "zone_id": self.zone_id,
            "release_time": self.release_time,
            "owner_id": self.owner_id,
            "state": self.state.value,
            "progress": self.progress,
            "epoch": self.epoch,
            "assigned_at": self.assigned_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "completed_by": self.completed_by,
            "lease_expiry": self.lease_expiry,
            "completion_claims": [list(c) for c in self.completion_claims],
        }

