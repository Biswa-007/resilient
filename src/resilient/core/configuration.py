"""Pydantic-validated configuration models for simulations and experiments."""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    """Base config model rejecting unknown fields."""

    model_config = ConfigDict(extra="forbid", frozen=False)


class ObstacleSpec(StrictModel):
    obstacle_id: str
    kind: Literal["circle", "rect"]
    cx: float | None = None
    cy: float | None = None
    radius: float | None = None
    x_min: float | None = None
    y_min: float | None = None
    x_max: float | None = None
    y_max: float | None = None

    @model_validator(mode="after")
    def _check_geometry(self) -> ObstacleSpec:
        if self.kind == "circle":
            if self.cx is None or self.cy is None or self.radius is None or self.radius <= 0:
                raise ValueError("Circle obstacle requires cx, cy, and radius > 0")
        else:
            if (
                self.x_min is None
                or self.y_min is None
                or self.x_max is None
                or self.y_max is None
            ):
                raise ValueError("Rect obstacle requires x_min, y_min, x_max, y_max")
            if self.x_max <= self.x_min or self.y_max <= self.y_min:
                raise ValueError("Rect obstacle max bounds must exceed min bounds")
        return self


class ZoneSpec(StrictModel):
    zone_id: str
    zone_type: Literal["search", "base", "hazard", "comm_dead_zone", "comm_degraded"] = "search"
    x_min: float
    y_min: float
    x_max: float
    y_max: float
    attenuation: float = Field(default=0.0, ge=0.0, le=1.0)


class WorldConfig(StrictModel):
    width: float = Field(default=100.0, gt=0.0)
    height: float = Field(default=100.0, gt=0.0)
    grid_resolution: float = Field(default=2.0, gt=0.0)
    obstacles: list[ObstacleSpec] = Field(default_factory=list)
    zones: list[ZoneSpec] = Field(default_factory=list)


class RobotSpec(StrictModel):
    robot_id: str
    position: tuple[float, float]
    speed: float = Field(default=2.0, gt=0.0)
    work_rate: float = Field(default=1.0, gt=0.0)
    capabilities: list[str] = Field(default_factory=lambda: ["survey"])
    battery_capacity: float = Field(default=100.0, gt=0.0)
    initial_battery: float = Field(default=100.0, ge=0.0)


class TaskSpec(StrictModel):
    task_id: str
    position: tuple[float, float]
    priority: float = Field(default=1.0, gt=0.0)
    execution_cost: float = Field(default=10.0, gt=0.0)
    required_capabilities: list[str] = Field(default_factory=list)
    estimated_duration: float = Field(default=10.0, gt=0.0)
    deadline: int | None = Field(default=None, ge=0)
    zone_id: str | None = None
    release_time: int = Field(default=0, ge=0)


class RobotTeamConfig(StrictModel):
    count: int = Field(default=10, ge=1, le=200)
    default_speed: float = Field(default=2.0, gt=0.0)
    default_work_rate: float = Field(default=1.0, gt=0.0)
    task_reach_radius: float = Field(default=2.0, gt=0.0)
    capability_pool: list[str] = Field(default_factory=lambda: ["survey", "inspect", "manipulate"])
    min_capabilities_per_robot: int = Field(default=2, ge=1)
    battery_capacity: float = Field(default=200.0, gt=0.0)
    idle_drain_per_tick: float = Field(default=0.005, ge=0.0)
    move_drain_per_unit: float = Field(default=0.04, ge=0.0)
    work_drain_per_unit: float = Field(default=0.06, ge=0.0)
    radio_drain_per_msg: float = Field(default=0.002, ge=0.0)
    low_battery_fraction: float = Field(default=0.2, ge=0.0, le=1.0)
    fail_on_empty_battery: bool = False
    placement: Literal["grid", "random", "perimeter", "base"] = "random"
    explicit_robots: list[RobotSpec] | None = None


class TaskSetConfig(StrictModel):
    count: int = Field(default=30, ge=0, le=1000)
    distribution: Literal["uniform", "clustered", "mixed"] = "uniform"
    priority_min: float = Field(default=1.0, gt=0.0)
    priority_max: float = Field(default=5.0, gt=0.0)
    cost_min: float = Field(default=6.0, gt=0.0)
    cost_max: float = Field(default=16.0, gt=0.0)
    capability_prob: float = Field(default=0.5, ge=0.0, le=1.0)
    require_single_capability: bool = True
    deadline_fraction: float = Field(default=0.0, ge=0.0, le=1.0)
    deadline_min: int = Field(default=200, ge=1)
    deadline_max: int = Field(default=900, ge=1)
    initial_knowledge: Literal["full", "discover"] = "full"
    explicit_tasks: list[TaskSpec] | None = None

    @model_validator(mode="after")
    def _check_ranges(self) -> TaskSetConfig:
        if self.priority_max < self.priority_min:
            raise ValueError("priority_max must be >= priority_min")
        if self.cost_max < self.cost_min:
            raise ValueError("cost_max must be >= cost_min")
        if self.deadline_max < self.deadline_min:
            raise ValueError("deadline_max must be >= deadline_min")
        return self


class CostFunctionConfig(StrictModel):
    distance_weight: float = Field(default=1.0, ge=0.0)
    priority_weight: float = Field(default=10.0, ge=0.0)
    execution_cost_weight: float = Field(default=0.5, ge=0.0)
    battery_weight: float = Field(default=2.0, ge=0.0)
    enforce_battery_constraint: bool = False
    battery_reserve_fraction: float = Field(default=0.05, ge=0.0, le=0.9)
    discount_factor: float = Field(default=0.995, gt=0.0, lt=1.0)
    cbba_travel_cost_weight: float = Field(default=0.0, ge=0.0)
    enforce_deadlines: bool = True
    specialist_bonus: float = Field(default=0.0, ge=0.0)


class CoordinationAlgorithm(StrEnum):
    GREEDY = "greedy"
    CBBA = "cbba"


class CoordinationConfig(StrictModel):
    algorithm: CoordinationAlgorithm = CoordinationAlgorithm.CBBA
    cost: CostFunctionConfig = Field(default_factory=CostFunctionConfig)
    cbba_max_bundle_size: int = Field(default=5, ge=1, le=50)
    cbba_consensus_interval: int = Field(default=1, ge=1)
    cbba_lock_in_progress: bool = True
    greedy_claim_interval: int = Field(default=2, ge=1)
    allow_task_replan: bool = True


class CommunicationConfig(StrictModel):
    topology: Literal["full", "range", "k_nearest", "ring"] = "full"
    comm_range: float = Field(default=60.0, gt=0.0)
    k_neighbors: int = Field(default=3, ge=1)
    block_by_obstacles: bool = False
    loss_model: Literal["none", "bernoulli", "gilbert_elliott", "distance"] = "none"
    bernoulli_loss: float = Field(default=0.0, ge=0.0, le=1.0)
    ge_p_gb: float = Field(default=0.05, ge=0.0, le=1.0)
    ge_p_bg: float = Field(default=0.20, ge=0.0, le=1.0)
    ge_eps_good: float = Field(default=0.01, ge=0.0, le=1.0)
    ge_eps_bad: float = Field(default=0.80, ge=0.0, le=1.0)
    distance_min_range: float = Field(default=20.0, ge=0.0)
    distance_max_range: float = Field(default=80.0, gt=0.0)
    distance_base_loss: float = Field(default=0.02, ge=0.0, le=1.0)
    distance_exponent: float = Field(default=2.0, gt=0.0)
    latency_model: Literal["constant", "uniform", "normal", "distance", "heavy_tail"] = "constant"
    min_delay: int = Field(default=1, ge=0)
    max_delay: int = Field(default=50, ge=1)
    constant_delay: int = Field(default=1, ge=0)
    uniform_low: int = Field(default=1, ge=0)
    uniform_high: int = Field(default=4, ge=0)
    normal_mean: float = Field(default=2.0, ge=0.0)
    normal_std: float = Field(default=1.0, ge=0.0)
    distance_latency_scale: float = Field(default=0.05, ge=0.0)
    heavy_tail_prob: float = Field(default=0.05, ge=0.0, le=1.0)
    heavy_tail_delay: int = Field(default=15, ge=1)
    bandwidth_enabled: bool = False
    max_messages_per_tick: int = Field(default=20, ge=1)
    max_bytes_per_tick: int = Field(default=4096, ge=64)
    bandwidth_policy: Literal["drop_tail", "priority"] = "priority"
    default_msg_ttl: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _check_comm(self) -> CommunicationConfig:
        if self.distance_max_range <= self.distance_min_range:
            raise ValueError("distance_max_range must be > distance_min_range")
        if self.uniform_high < self.uniform_low:
            raise ValueError("uniform_high must be >= uniform_low")
        if self.max_delay < self.min_delay:
            raise ValueError("max_delay must be >= min_delay")
        return self


class FailureDetectorType(StrEnum):
    IMMEDIATE = "immediate"
    FIXED = "fixed"
    ADAPTIVE_EWMA = "adaptive_ewma"
    PHI_ACCRUAL = "phi_accrual"
    CONSENSUS = "consensus"
    CLASSIFIER = "classifier"


class FailureDetectionConfig(StrictModel):
    detector: FailureDetectorType = FailureDetectorType.FIXED
    heartbeat_interval: int = Field(default=5, ge=1)
    immediate_miss_multiplier: int = Field(default=2, ge=1)
    suspect_timeout: int = Field(default=15, ge=1)
    unreachable_timeout: int = Field(default=30, ge=1)
    confirmed_fail_timeout: int = Field(default=60, ge=1)
    adaptive_alpha: float = Field(default=0.2, gt=0.0, le=1.0)
    adaptive_beta: float = Field(default=0.25, gt=0.0, le=1.0)
    adaptive_margin_k: float = Field(default=4.0, gt=0.0)
    adaptive_min_timeout: int = Field(default=12, ge=1)
    adaptive_max_timeout: int = Field(default=150, ge=1)
    phi_window_size: int = Field(default=20, ge=3)
    phi_min_samples: int = Field(default=4, ge=2)
    phi_suspect: float = Field(default=1.5, gt=0.0)
    phi_unreachable: float = Field(default=3.0, gt=0.0)
    phi_confirm: float = Field(default=6.0, gt=0.0)
    phi_min_std: float = Field(default=1.0, gt=0.0)
    consensus_quorum_fraction: float = Field(default=0.6, gt=0.0, le=1.0)
    consensus_vote_ttl: int = Field(default=20, ge=1)
    consensus_base_detector: Literal["fixed", "adaptive_ewma", "phi_accrual"] = "adaptive_ewma"
    consensus_require_neighbor: bool = True
    classifier_confirm_threshold: float = Field(default=0.70, gt=0.0, le=1.0)
    classifier_unreachable_threshold: float = Field(default=0.45, gt=0.0, le=1.0)
    recovery_stabilization_ticks: int = Field(default=5, ge=0)
    indirect_liveness_mode: Literal[
        "none",
        "indirect_veto",
        "liveness_gossip",
    ] = "none"
    never_heard_cap_unreachable: bool = False
    liveness_gossip_veto_window: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _check_timeouts(self) -> FailureDetectionConfig:
        if not (self.suspect_timeout <= self.unreachable_timeout <= self.confirmed_fail_timeout):
            raise ValueError(
                "Timeouts must satisfy suspect_timeout <= unreachable_timeout <= confirmed_fail_timeout"
            )
        if self.adaptive_max_timeout < self.adaptive_min_timeout:
            raise ValueError("adaptive_max_timeout must be >= adaptive_min_timeout")
        if not (self.phi_suspect <= self.phi_unreachable <= self.phi_confirm):
            raise ValueError("Phi thresholds must satisfy suspect <= unreachable <= confirm")
        return self


class RecoveryConfig(StrictModel):
    reallocation_policy: Literal[
        "immediate_on_suspect",
        "wait_until_confirmed",
        "lease_expiry",
        "conservative_hold",
    ] = "wait_until_confirmed"
    lease_enabled: bool = True
    lease_duration: int = Field(default=45, ge=1)
    lease_renew_interval: int = Field(default=15, ge=1)
    lease_grace_period: int = Field(default=10, ge=0)
    handoff_enabled: bool = True
    handoff_battery_threshold: float = Field(default=0.15, ge=0.0, le=1.0)
    handoff_timeout: int = Field(default=15, ge=1)
    reconciliation_enabled: bool = True
    reconcile_on_reconnect: bool = True
    reconcile_interval: int = Field(default=25, ge=1)
    duplicate_completion_policy: Literal[
        "first_claim_wins",
        "highest_priority_owner",
        "flag_conflict",
    ] = "first_claim_wins"


class FaultEventType(StrEnum):
    ROBOT_FAILURE = "robot_failure"
    ROBOT_RECOVERY = "robot_recovery"
    ISOLATE_ROBOT = "isolate_robot"
    RECONNECT_ROBOT = "reconnect_robot"
    CREATE_PARTITION = "create_partition"
    HEAL_PARTITION = "heal_partition"
    SET_PACKET_LOSS = "set_packet_loss"
    INJECT_TASK = "inject_task"


class FaultEventSpec(StrictModel):
    tick: int = Field(ge=0)
    event_type: FaultEventType
    robot_ids: list[str] = Field(default_factory=list)
    groups: list[list[str]] = Field(default_factory=list)
    packet_loss: float | None = Field(default=None, ge=0.0, le=1.0)
    task: TaskSpec | None = None
    note: str = ""


class SimulationConfig(StrictModel):
    """Top-level validated configuration for a single simulation run."""

    scenario_name: str = "baseline"
    duration_ticks: int = Field(default=1000, ge=1, le=50000)
    dt: float = Field(default=1.0, gt=0.0)
    seed: int = Field(default=42, ge=0)
    world: WorldConfig = Field(default_factory=WorldConfig)
    robots: RobotTeamConfig = Field(default_factory=RobotTeamConfig)
    tasks: TaskSetConfig = Field(default_factory=TaskSetConfig)
    coordination: CoordinationConfig = Field(default_factory=CoordinationConfig)
    communication: CommunicationConfig = Field(default_factory=CommunicationConfig)
    failure_detection: FailureDetectionConfig = Field(default_factory=FailureDetectionConfig)
    recovery: RecoveryConfig = Field(default_factory=RecoveryConfig)
    fault_schedule: list[FaultEventSpec] = Field(default_factory=list)
    record_events: bool = True
    record_snapshots: bool = False
    snapshot_interval: int = Field(default=1, ge=1)
    convergence_stability_window: int = Field(default=20, ge=1)

    def config_hash(self) -> str:
        """Deterministic SHA-256 hex digest of the canonical JSON representation."""
        raw = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def sim_config_hash(self) -> str:
        """Canonical simulation hash excluding recording-only flags (for dedup/resume)."""
        data = self.model_dump(mode="json")
        for key in ("record_events", "record_snapshots", "snapshot_interval"):
            data.pop(key, None)
        raw = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def to_yaml(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            yaml.safe_dump(self.model_dump(mode="json"), f, sort_keys=False)

    def to_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump(self.model_dump(mode="json"), f, indent=2)

    @classmethod
    def from_file(cls, path: Path) -> SimulationConfig:
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() in {".yaml", ".yml"}:
            data: dict[str, Any] = yaml.safe_load(text)
        else:
            data = json.loads(text)
        return cls.model_validate(data)

