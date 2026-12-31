"""Shared cost/reward definitions and abstract allocator interfaces."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Any

from resilient.agents.battery import BatteryModel
from resilient.agents.capabilities import capability_efficiency, has_required_capabilities
from resilient.communication.message import Message
from resilient.core.configuration import CostFunctionConfig
from resilient.environment.map import euclidean_distance
from resilient.environment.obstacles import Point2D
from resilient.tasks.task import Task


def compute_greedy_cost(
    *,
    robot_pos: Point2D,
    robot_caps: frozenset[str],
    battery: BatteryModel,
    task: Task,
    cfg: CostFunctionConfig,
    speed: float = 2.0,
    current_tick: int = 0,
) -> float:
    """Explicit configurable cost function for greedy allocation (lower is better).

    Returns ``math.inf`` when infeasible (capability mismatch, deadline miss, or
    battery deficit when ``enforce_battery_constraint=True``).
    """
    if not has_required_capabilities(robot_caps, task.required_capabilities):
        return math.inf
    dist = euclidean_distance(robot_pos, task.position)
    eff = capability_efficiency(robot_caps, task.required_capabilities, cfg.specialist_bonus)
    exec_time = task.execution_cost / max(eff, 1e-6)
    if (
        cfg.enforce_deadlines
        and task.deadline is not None
        and current_tick + dist / max(speed, 1e-6) + exec_time > task.deadline
    ):
        return math.inf
    est_energy = battery.estimate_task_cost(dist, task.execution_cost)
    if cfg.enforce_battery_constraint and not battery.can_afford(
        est_energy, reserve_fraction=cfg.battery_reserve_fraction
    ):
        return math.inf
    energy_ratio = est_energy / max(battery.level, 1e-3)
    return (
        cfg.distance_weight * dist
        + cfg.execution_cost_weight * exec_time
        + cfg.battery_weight * energy_ratio
        - cfg.priority_weight * task.priority
    )


def compute_task_reward(
    *,
    robot_caps: frozenset[str],
    task: Task,
    cfg: CostFunctionConfig,
) -> float:
    """Positive base reward ``R_j`` for CBBA time-discounted path scoring."""
    if not has_required_capabilities(robot_caps, task.required_capabilities):
        return 0.0
    eff = capability_efficiency(robot_caps, task.required_capabilities, cfg.specialist_bonus)
    return cfg.priority_weight * task.priority * eff


class BaseAllocator(ABC):
    """Decentralized per-agent task allocator interface."""

    @abstractmethod
    def step(
        self,
        *,
        tick: int,
        robot_pos: Point2D,
        robot_caps: frozenset[str],
        speed: float,
        work_rate: float,
        battery: BatteryModel,
        known_tasks: dict[str, Task],
        active_task_id: str | None,
        completed_task_ids: set[str],
        seq_allocator: Any,
    ) -> tuple[list[str], list[Message]]:
        """Update local assignment plan and emit outgoing coordination messages.

        Returns ``(ordered_assigned_task_ids, outgoing_messages)``.
        """

    @abstractmethod
    def handle_message(self, msg: Message, tick: int) -> bool:
        """Process an incoming coordination message. Returns True if local beliefs changed."""

    @abstractmethod
    def get_owner_beliefs(self) -> dict[str, str | None]:
        """Return agent's local belief mapping ``task_id -> owner_robot_id | None``."""

    def get_task_epochs(self) -> dict[str, int]:
        """Return agent's local epoch mapping ``task_id -> epoch`` (empty if unsupported)."""
        return {}

    def get_completed_tasks(self) -> dict[str, tuple[str, int]]:
        """Return canonical completion tombstones ``task_id -> (robot_id, tick)``."""
        return {}

    def set_active_lock(self, task_id: str | None) -> None:  # noqa: B027
        """Optional hook registering an active ``IN_PROGRESS`` execution lock."""

    @abstractmethod
    def notify_task_released(self, task_id: str, new_epoch: int, tick: int) -> None:
        """Invalidate local claim/bid for a strictly newer release (``new_epoch > current_epoch``).

        Semantics:
        - Newer release (``new_epoch > current_epoch``): advance epoch, clear bid/owner, drop local assignment.
        - Duplicate release (``new_epoch == current_epoch``, unassigned): idempotent no-op.
        - Release after reassignment (``new_epoch == current_epoch``, assigned): no-op; never revokes valid owner.
        - Stale release (``new_epoch < current_epoch``): no-op.
        """

    @abstractmethod
    def notify_task_completed(self, task_id: str, completed_by: str, tick: int) -> None:
        """Record canonical tombstone using monotonic earliest ``(tick, completed_by)``."""

    @abstractmethod
    def force_yield_task(self, task_id: str, winning_owner: str | None, new_epoch: int, tick: int) -> None:
        """Apply reconciliation or handoff ownership decision if ``new_epoch >= current_epoch``.

        Must ignore stale ``new_epoch < current_epoch``, preserve existing bids when
        ``(new_epoch, winning_owner)`` already matches the local plan, and adopt
        ``task_id`` into the active plan when ``winning_owner`` is this robot.
        """

    @abstractmethod
    def reset(self) -> None:
        """Clear internal allocator state."""


class ExperimentalAllocatorBase(BaseAllocator):
    """Extensible interface for future communication-aware task allocators.

    Accepts optional local communication-quality estimates without altering
    baseline Greedy or CBBA implementations. No unvalidated algorithm is
    bundled here.
    """

    def update_comm_estimates(
        self,
        peer_loss_estimates: dict[str, float],
        peer_reachability: dict[str, bool],
    ) -> None:
        """Optional hook receiving agent-local communication observations."""
        self._peer_loss_estimates = dict(peer_loss_estimates)
        self._peer_reachability = dict(peer_reachability)

