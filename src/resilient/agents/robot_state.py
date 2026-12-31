"""Robot operational states, neighbor records, and strictly local internal state."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum

from resilient.environment.obstacles import Point2D
from resilient.fault_detection.suspicion_state import PeerAssessment
from resilient.tasks.task import Task


class OperationalState(StrEnum):
    """Operational state of an individual robot agent."""

    ACTIVE = "ACTIVE"
    IDLE = "IDLE"
    DEGRADED = "DEGRADED"
    COMMUNICATION_ISOLATED = "COMMUNICATION_ISOLATED"
    FAILED = "FAILED"
    RECOVERING = "RECOVERING"


ALLOWED_ROBOT_TRANSITIONS: dict[OperationalState, frozenset[OperationalState]] = {
    OperationalState.IDLE: frozenset(
        {
            OperationalState.ACTIVE,
            OperationalState.DEGRADED,
            OperationalState.COMMUNICATION_ISOLATED,
            OperationalState.FAILED,
            OperationalState.RECOVERING,
        }
    ),
    OperationalState.ACTIVE: frozenset(
        {
            OperationalState.IDLE,
            OperationalState.DEGRADED,
            OperationalState.COMMUNICATION_ISOLATED,
            OperationalState.FAILED,
            OperationalState.RECOVERING,
        }
    ),
    OperationalState.DEGRADED: frozenset(
        {
            OperationalState.ACTIVE,
            OperationalState.IDLE,
            OperationalState.COMMUNICATION_ISOLATED,
            OperationalState.FAILED,
            OperationalState.RECOVERING,
        }
    ),
    OperationalState.COMMUNICATION_ISOLATED: frozenset(
        {
            OperationalState.ACTIVE,
            OperationalState.IDLE,
            OperationalState.DEGRADED,
            OperationalState.RECOVERING,
            OperationalState.FAILED,
        }
    ),
    OperationalState.RECOVERING: frozenset(
        {
            OperationalState.ACTIVE,
            OperationalState.IDLE,
            OperationalState.DEGRADED,
            OperationalState.COMMUNICATION_ISOLATED,
            OperationalState.FAILED,
        }
    ),
    OperationalState.FAILED: frozenset(
        {
            OperationalState.RECOVERING,  # only on explicit scheduled recovery
        }
    ),
}


class InvalidRobotTransitionError(ValueError):
    """Raised when an invalid operational state transition is requested."""


def validate_robot_transition(current: OperationalState, target: OperationalState) -> None:
    if target == current:
        return
    if target not in ALLOWED_ROBOT_TRANSITIONS[current]:
        raise InvalidRobotTransitionError(
            f"Illegal robot state transition: {current.value} -> {target.value}"
        )


@dataclass(slots=True)
class NeighborRecord:
    """Strictly message-derived belief about a peer robot."""

    peer_id: str
    last_heard_tick: int | None = None
    last_heartbeat_seq: int | None = None
    last_position: Point2D | None = None
    last_operational_state: str | None = None
    last_active_task_id: str | None = None
    last_active_task_progress: float = 0.0
    last_estimated_loss_rate: float | None = None
    observed_peers: frozenset[str] = field(default_factory=frozenset)
    messages_received: int = 0
    estimated_packet_loss: float = 0.0


@dataclass(frozen=True, slots=True)
class CommHistoryEntry:
    """Compact record of a received or transmitted message for local diagnostics."""

    tick: int
    direction: str  # "rx" or "tx"
    peer_id: str
    msg_type: str
    seq_num: int
    latency: int | None = None


@dataclass(slots=True)
class RobotInternalState:
    """Mutable local memory owned exclusively by a single ``RobotAgent``."""

    robot_id: str
    position: Point2D
    velocity: Point2D = (0.0, 0.0)
    speed: float = 2.0
    work_rate: float = 1.0
    task_reach_radius: float = 2.0
    capabilities: frozenset[str] = field(default_factory=frozenset)
    operational_state: OperationalState = OperationalState.IDLE

    assigned_tasks: list[str] = field(default_factory=list)
    completed_tasks: list[str] = field(default_factory=list)
    active_task_id: str | None = None
    # Offline execution buffer: tasks the robot physically worked on/completed locally
    local_task_work: dict[str, float] = field(default_factory=dict)
    local_tasks: dict[str, Task] = field(default_factory=dict)

    neighbors: dict[str, NeighborRecord] = field(default_factory=dict)
    last_heartbeat_timestamps: dict[str, int] = field(default_factory=dict)
    suspicion_map: dict[str, PeerAssessment] = field(default_factory=dict)
    comm_history: deque[CommHistoryEntry] = field(default_factory=lambda: deque(maxlen=256))
    known_peer_ids: frozenset[str] = field(default_factory=frozenset)
    trajectory: list[Point2D] = field(default_factory=list)
    next_msg_seq: int = 0
    next_heartbeat_seq: int = 0
    last_any_rx_tick: int | None = None
    reconnected_since_tick: int | None = None
    stale_yields: int = 0
    handoffs_sent: int = 0
    handoffs_received: int = 0

    def transition_state(self, new_state: OperationalState) -> None:
        validate_robot_transition(self.operational_state, new_state)
        self.operational_state = new_state

    def allocate_msg_seq(self) -> int:
        seq = self.next_msg_seq
        self.next_msg_seq += 1
        return seq

    def allocate_heartbeat_seq(self) -> int:
        seq = self.next_heartbeat_seq
        self.next_heartbeat_seq += 1
        return seq

    def record_comm(self, entry: CommHistoryEntry) -> None:
        self.comm_history.append(entry)

