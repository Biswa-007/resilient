"""Built-in reproducible experiment scenario builders (Experiments A through H)."""

from __future__ import annotations

from resilient.core.configuration import (
    CommunicationConfig,
    CoordinationAlgorithm,
    CoordinationConfig,
    FailureDetectionConfig,
    FailureDetectorType,
    FaultEventSpec,
    FaultEventType,
    RecoveryConfig,
    RobotTeamConfig,
    SimulationConfig,
    TaskSetConfig,
    WorldConfig,
)


def _base_config(
    *,
    scenario_name: str,
    seed: int = 42,
    duration_ticks: int = 1000,
    num_robots: int = 10,
    num_tasks: int = 30,
    algorithm: CoordinationAlgorithm = CoordinationAlgorithm.CBBA,
    detector: FailureDetectorType = FailureDetectorType.FIXED,
    reallocation_policy: str = "wait_until_confirmed",
) -> SimulationConfig:
    return SimulationConfig(
        scenario_name=scenario_name,
        seed=seed,
        duration_ticks=duration_ticks,
        world=WorldConfig(width=100.0, height=100.0),
        robots=RobotTeamConfig(count=num_robots),
        tasks=TaskSetConfig(count=num_tasks),
        coordination=CoordinationConfig(algorithm=algorithm),
        communication=CommunicationConfig(topology="full", loss_model="none"),
        failure_detection=FailureDetectionConfig(detector=detector),
        recovery=RecoveryConfig(reallocation_policy=reallocation_policy),  # type: ignore[arg-type]
    )


def build_scenario(
    name: str,
    *,
    seed: int = 42,
    algorithm: CoordinationAlgorithm | str = CoordinationAlgorithm.CBBA,
    detector: FailureDetectorType | str = FailureDetectorType.FIXED,
    duration_ticks: int = 1000,
    num_robots: int = 10,
    num_tasks: int = 30,
    packet_loss: float = 0.2,
    reallocation_policy: str = "wait_until_confirmed",
) -> SimulationConfig:
    """Construct a named benchmark scenario configuration (A–H)."""
    alg = CoordinationAlgorithm(algorithm)
    det = FailureDetectorType(detector)
    key = name.lower().strip()

    if key in {"a", "baseline"}:
        return _base_config(
            scenario_name="baseline",
            seed=seed,
            duration_ticks=duration_ticks,
            num_robots=num_robots,
            num_tasks=num_tasks,
            algorithm=alg,
            detector=det,
            reallocation_policy=reallocation_policy,
        )

    if key in {"b", "random_packet_loss"}:
        cfg = _base_config(
            scenario_name="random_packet_loss",
            seed=seed,
            duration_ticks=duration_ticks,
            num_robots=num_robots,
            num_tasks=num_tasks,
            algorithm=alg,
            detector=det,
            reallocation_policy=reallocation_policy,
        )
        cfg.communication.loss_model = "bernoulli"
        cfg.communication.bernoulli_loss = packet_loss
        return cfg

    if key in {"c", "bursty_packet_loss"}:
        cfg = _base_config(
            scenario_name="bursty_packet_loss",
            seed=seed,
            duration_ticks=duration_ticks,
            num_robots=num_robots,
            num_tasks=num_tasks,
            algorithm=alg,
            detector=det,
            reallocation_policy=reallocation_policy,
        )
        cfg.communication.loss_model = "gilbert_elliott"
        cfg.communication.ge_p_gb = 0.08
        cfg.communication.ge_p_bg = 0.15
        cfg.communication.ge_eps_good = 0.02
        cfg.communication.ge_eps_bad = 0.90
        return cfg

    if key in {"d", "temporary_disconnection"}:
        cfg = _base_config(
            scenario_name="temporary_disconnection",
            seed=seed,
            duration_ticks=duration_ticks,
            num_robots=num_robots,
            num_tasks=num_tasks,
            algorithm=alg,
            detector=det,
            reallocation_policy=reallocation_policy,
        )
        target = "r3" if num_robots > 3 else "r0"
        cfg.fault_schedule = [
            FaultEventSpec(
                tick=min(80, duration_ticks // 5),
                event_type=FaultEventType.ISOLATE_ROBOT,
                robot_ids=[target],
                note=f"{target} loses communication while remaining operational",
            ),
            FaultEventSpec(
                tick=min(280, duration_ticks // 2),
                event_type=FaultEventType.RECONNECT_ROBOT,
                robot_ids=[target],
                note=f"{target} reconnects and reconciles",
            ),
        ]
        return cfg

    if key in {"e", "permanent_failure"}:
        cfg = _base_config(
            scenario_name="permanent_failure",
            seed=seed,
            duration_ticks=duration_ticks,
            num_robots=num_robots,
            num_tasks=num_tasks,
            algorithm=alg,
            detector=det,
            reallocation_policy=reallocation_policy,
        )
        target = "r2" if num_robots > 2 else "r0"
        cfg.fault_schedule = [
            FaultEventSpec(
                tick=min(100, duration_ticks // 4),
                event_type=FaultEventType.ROBOT_FAILURE,
                robot_ids=[target],
                note=f"{target} permanently stops functioning",
            ),
        ]
        return cfg

    if key in {"f", "network_partition"}:
        cfg = _base_config(
            scenario_name="network_partition",
            seed=seed,
            duration_ticks=duration_ticks,
            num_robots=num_robots,
            num_tasks=num_tasks,
            algorithm=alg,
            detector=det,
            reallocation_policy=reallocation_policy,
        )
        half = max(1, num_robots // 2)
        g1 = [f"r{i}" for i in range(half)]
        g2 = [f"r{i}" for i in range(half, num_robots)]
        cfg.fault_schedule = [
            FaultEventSpec(
                tick=min(80, duration_ticks // 5),
                event_type=FaultEventType.CREATE_PARTITION,
                groups=[g1, g2],
                note="team splits into two disconnected groups",
            ),
        ]
        return cfg

    if key in {"g", "reconnection"}:
        cfg = _base_config(
            scenario_name="reconnection",
            seed=seed,
            duration_ticks=duration_ticks,
            num_robots=num_robots,
            num_tasks=num_tasks,
            algorithm=alg,
            detector=det,
            reallocation_policy=reallocation_policy,
        )
        half = max(1, num_robots // 2)
        g1 = [f"r{i}" for i in range(half)]
        g2 = [f"r{i}" for i in range(half, num_robots)]
        cfg.fault_schedule = [
            FaultEventSpec(
                tick=min(80, duration_ticks // 6),
                event_type=FaultEventType.CREATE_PARTITION,
                groups=[g1, g2],
                note="team splits into two disconnected groups",
            ),
            FaultEventSpec(
                tick=min(300, duration_ticks // 2),
                event_type=FaultEventType.HEAL_PARTITION,
                note="partition heals and groups reconcile",
            ),
        ]
        return cfg

    if key in {"h", "scaling"}:
        return _base_config(
            scenario_name=f"scaling_{num_robots}r_{num_tasks}t",
            seed=seed,
            duration_ticks=duration_ticks,
            num_robots=num_robots,
            num_tasks=num_tasks,
            algorithm=alg,
            detector=det,
            reallocation_policy=reallocation_policy,
        )

    raise ValueError(
        f"Unknown scenario {name!r}. Valid options: baseline (A), random_packet_loss (B), "
        "bursty_packet_loss (C), temporary_disconnection (D), permanent_failure (E), "
        "network_partition (F), reconnection (G), scaling (H)."
    )


SCENARIO_NAMES: tuple[str, ...] = (
    "baseline",
    "random_packet_loss",
    "bursty_packet_loss",
    "temporary_disconnection",
    "permanent_failure",
    "network_partition",
    "reconnection",
    "scaling",
)

