"""Immutable simulation snapshots and compact online evaluation trace."""

from __future__ import annotations

from dataclasses import dataclass, field

from resilient.environment.obstacles import Point2D


@dataclass(frozen=True, slots=True)
class RobotSnapshot:
    robot_id: str
    position: Point2D
    operational_state: str
    battery_fraction: float
    active_task_id: str | None
    assigned_tasks: tuple[str, ...]
    completed_tasks: tuple[str, ...]
    suspicion_states: dict[str, str]
    stale_yields: int
    handoffs_sent: int
    handoffs_received: int


@dataclass(frozen=True, slots=True)
class TaskSnapshot:
    task_id: str
    position: Point2D
    priority: float
    state: str
    owner_id: str | None
    completed_by: str | None
    progress_fraction: float
    epoch: int
    deadline: int | None
    required_capabilities: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NetworkSnapshot:
    active_edges: tuple[tuple[str, str, float], ...]
    connected_components: tuple[tuple[str, ...], ...]
    partition_active: bool
    isolated_robots: tuple[str, ...]
    total_sent: int
    total_delivered: int
    lost_channel: int
    lost_partition: int
    lost_bandwidth: int
    lost_range: int


@dataclass(frozen=True, slots=True)
class SimulationSnapshot:
    """Point-in-time snapshot used for dashboard replay and debugging."""

    tick: int
    robots: tuple[RobotSnapshot, ...]
    tasks: tuple[TaskSnapshot, ...]
    network: NetworkSnapshot
    completed_count: int
    expired_count: int
    duplicate_assignment_now: int


@dataclass(slots=True)
class FailureIncident:
    robot_id: str
    failure_tick: int
    observer_confirmed_at: dict[str, int] = field(default_factory=dict)
    expected_observers: set[str] = field(default_factory=set)


@dataclass(slots=True)
class RecoveryIncident:
    robot_id: str
    recovery_tick: int
    affected_observers: set[str] = field(default_factory=set)
    observer_recovered_at: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class SimulationTrace:
    """Compact constant-memory evaluation counters recorded during execution."""

    # Tick-pair ground-truth failure-detection confusion matrix
    fd_tp: int = 0
    fd_fp: int = 0
    fd_fn: int = 0
    fd_tn: int = 0
    false_failure_declarations: int = 0
    failure_incidents: list[FailureIncident] = field(default_factory=list)
    recovery_incidents: list[RecoveryIncident] = field(default_factory=list)

    # Coordination counters
    duplicate_assignment_ticks: int = 0
    duplicate_assignment_events: int = 0
    duplicate_assignment_episodes: int = 0
    consistency_sum: float = 0.0
    consistency_samples: int = 0
    final_consistency: float | None = None
    convergence_tick: int | None = None
    post_heal_convergence_tick: int | None = None
    last_perturbation_heal_tick: int | None = None
    pending_tasks_at_last_heal: set[str] = field(default_factory=set)
    reassignment_events: int = 0
    stale_yield_events: int = 0
    stale_yield_reconcile_same_epoch: int = 0
    stale_yield_reconcile_same_epoch_active: int = 0
    stale_yield_reconcile_higher_epoch: int = 0
    stale_yield_reconcile_release: int = 0
    stale_yield_task_update_release: int = 0
    stale_yield_lease_renew_higher_epoch: int = 0
    stale_yield_allocator_higher_epoch: int = 0
    handoff_completed_events: int = 0
    lease_expired_events: int = 0
    unique_lease_expirations: int = 0
    reconciliation_events: int = 0
    reconciliation_active_updates: int = 0
    task_release_events: int = 0
    total_work_units: float = 0.0

    # Mission counters
    mission_completion_tick: int | None = None
    repaired_after_heal_completed: int = 0

    # Optional replay snapshots (only populated when config.record_snapshots=True)
    snapshots: list[SimulationSnapshot] = field(default_factory=list)

