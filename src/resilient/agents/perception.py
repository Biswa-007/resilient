"""Strictly local perception snapshots delivered to individual robots."""

from __future__ import annotations

from dataclasses import dataclass, field

from resilient.communication.message import Message
from resilient.environment.obstacles import Point2D
from resilient.tasks.task import Task


@dataclass(frozen=True, slots=True)
class LocalObservation:
    """Everything a single robot is legally allowed to observe on tick ``t``.

    Contains ZERO references to ``SimulationEngine``, ``World``, ``TaskManager``,
    or sibling ``RobotAgent`` objects.
    """

    tick: int
    inbox_messages: tuple[Message, ...]
    discovered_tasks: tuple[Task, ...] = ()
    expired_task_ids: tuple[str, ...] = ()
    nearby_obstacle_hint: bool = False
    target_waypoint: Point2D | None = None
    dt: float = 1.0
    extra_events: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class RobotAction:
    """Intent returned by an agent's local decision engine for tick ``t``."""

    robot_id: str
    desired_goal: Point2D | None = None
    max_move_distance: float = 0.0
    work_task_id: str | None = None
    work_units: float = 0.0
    completed_task_id: str | None = None
    outgoing_messages: tuple[Message, ...] = ()
    emitted_events: tuple[tuple[str, str | None, dict[str, object]], ...] = ()

