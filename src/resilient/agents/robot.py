"""Autonomous robot agent encapsulating strictly local state and decision logic."""

from __future__ import annotations

from collections.abc import Iterable

from resilient.agents.battery import BatteryModel
from resilient.agents.decision_engine import DecisionEngine
from resilient.agents.perception import LocalObservation, RobotAction
from resilient.agents.robot_state import OperationalState, RobotInternalState
from resilient.coordination.assignment_manager import AssignmentManager
from resilient.coordination.base_allocator import BaseAllocator
from resilient.coordination.cbba import CBBAAllocator
from resilient.coordination.greedy import GreedyAllocator
from resilient.core.configuration import CoordinationAlgorithm, SimulationConfig
from resilient.environment.obstacles import Point2D
from resilient.fault_detection.failure_monitor import FailureMonitor
from resilient.recovery.handoff import HandoffProtocol
from resilient.recovery.reconciliation import ReconciliationEngine
from resilient.recovery.task_lease import LeaseManager
from resilient.recovery.task_reallocation import TaskReallocationPolicy
from resilient.tasks.task import Task


def _build_allocator(robot_id: str, config: SimulationConfig) -> BaseAllocator:
    if config.coordination.algorithm == CoordinationAlgorithm.CBBA:
        return CBBAAllocator(robot_id=robot_id, config=config.coordination)
    if config.coordination.algorithm == CoordinationAlgorithm.GREEDY:
        return GreedyAllocator(robot_id=robot_id, config=config.coordination)
    raise ValueError(f"Unsupported coordination algorithm: {config.coordination.algorithm}")


class RobotAgent:
    """Independent robot agent with zero references to simulator or sibling agents."""

    def __init__(
        self,
        *,
        robot_id: str,
        initial_position: Point2D,
        speed: float,
        work_rate: float,
        task_reach_radius: float,
        capabilities: Iterable[str],
        battery: BatteryModel,
        config: SimulationConfig,
        known_peer_ids: Iterable[str],
        initial_tasks: dict[str, Task] | None = None,
    ) -> None:
        self.robot_id = robot_id
        peer_set = frozenset(pid for pid in known_peer_ids if pid != robot_id)
        local_tasks = {k: v.clone() for k, v in (initial_tasks or {}).items()}
        self.state = RobotInternalState(
            robot_id=robot_id,
            position=initial_position,
            speed=speed,
            work_rate=work_rate,
            task_reach_radius=task_reach_radius,
            capabilities=frozenset(capabilities),
            operational_state=OperationalState.IDLE,
            local_tasks=local_tasks,
            known_peer_ids=peer_set,
            trajectory=[initial_position],
        )
        self.battery = battery
        self._config = config.model_copy(deep=True)
        self.allocator = _build_allocator(robot_id, self._config)
        self.assignments = AssignmentManager(robot_id)
        for tid in local_tasks:
            self.assignments.ensure(tid)
        self.failure_monitor = FailureMonitor(
            robot_id=robot_id,
            config=self._config.failure_detection,
            known_peers=peer_set,
        )
        self.leases = LeaseManager(
            enabled=self._config.recovery.lease_enabled,
            lease_duration=self._config.recovery.lease_duration,
            renew_interval=self._config.recovery.lease_renew_interval,
            grace_period=self._config.recovery.lease_grace_period,
        )
        self.reallocation_policy = TaskReallocationPolicy(self._config.recovery.reallocation_policy)
        self.handoff = HandoffProtocol(
            enabled=self._config.recovery.handoff_enabled,
            timeout_ticks=self._config.recovery.handoff_timeout,
        )
        self.reconciler = ReconciliationEngine(enabled=self._config.recovery.reconciliation_enabled)
        self.decision_engine = DecisionEngine(
            robot_id=robot_id,
            config=self._config,
            allocator=self.allocator,
            assignment_manager=self.assignments,
            failure_monitor=self.failure_monitor,
            lease_manager=self.leases,
            reallocation_policy=self.reallocation_policy,
            handoff=self.handoff,
            reconciler=self.reconciler,
        )

    @property
    def position(self) -> Point2D:
        return self.state.position

    @property
    def operational_state(self) -> OperationalState:
        return self.state.operational_state

    def is_failed(self) -> bool:
        return self.state.operational_state == OperationalState.FAILED

    def apply_physical_failure(self) -> None:
        self.state.transition_state(OperationalState.FAILED)
        self.state.velocity = (0.0, 0.0)

    def apply_physical_recovery(self, tick: int = 0) -> None:
        if self.state.operational_state == OperationalState.FAILED:
            self.state.transition_state(OperationalState.RECOVERING)
            self.failure_monitor.reset_for_recovery(tick)
            self.state.suspicion_map = dict(self.failure_monitor.assessments)
            self.decision_engine._was_isolated = False
            self.decision_engine._recovering_tick = None

    def step(self, observation: LocalObservation) -> RobotAction:
        """Execute one autonomous decision tick strictly from ``observation``."""
        if self.is_failed():
            return RobotAction(robot_id=self.robot_id)
        self.battery.consume_idle()
        if self.battery.fail_on_empty and self.battery.is_depleted:
            self.apply_physical_failure()
            return RobotAction(
                robot_id=self.robot_id,
                emitted_events=(("BATTERY_DEPLETED", self.robot_id, {"battery": 0.0}),),
            )
        action = self.decision_engine.step(self.state, self.battery, observation)
        if action.outgoing_messages:
            self.battery.consume_radio(len(action.outgoing_messages))
        if action.work_units > 0.0:
            self.battery.consume_work(action.work_units)
        if self.battery.fail_on_empty and self.battery.is_depleted:
            self.apply_physical_failure()
            return RobotAction(
                robot_id=self.robot_id,
                desired_goal=None,
                max_move_distance=0.0,
                work_task_id=action.work_task_id,
                work_units=action.work_units,
                completed_task_id=action.completed_task_id,
                outgoing_messages=action.outgoing_messages,
                emitted_events=action.emitted_events
                + (("BATTERY_DEPLETED", self.robot_id, {"battery": 0.0}),),
            )
        return action

    def commit_motion(self, new_position: Point2D, distance_moved: float) -> bool:
        """Update robot pose after arena clamping. Returns True if motion depleted battery."""
        prev = self.state.position
        self.state.position = new_position
        self.state.velocity = (new_position[0] - prev[0], new_position[1] - prev[1])
        self.battery.consume_move(distance_moved)
        if len(self.state.trajectory) == 0 or distance_moved > 1e-6:
            self.state.trajectory.append(new_position)
        if self.battery.fail_on_empty and self.battery.is_depleted and not self.is_failed():
            self.apply_physical_failure()
            return True
        return False

    def get_owner_beliefs(self) -> dict[str, str | None]:
        return self.allocator.get_owner_beliefs()

    def get_active_owned_tasks(self) -> list[str]:
        return list(self.state.assigned_tasks)

