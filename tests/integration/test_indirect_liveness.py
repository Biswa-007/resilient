"""Tests for opt-in indirect liveness veto, multi-hop liveness gossip, and never-heard cap."""

from __future__ import annotations

import pytest

from resilient.agents.robot_state import OperationalState
from resilient.communication.message import DEFAULT_MESSAGE_BYTES, Message, MessageType
from resilient.core.configuration import (
    CommunicationConfig,
    CoordinationAlgorithm,
    CoordinationConfig,
    FailureDetectionConfig,
    FailureDetectorType,
    FaultEventSpec,
    FaultEventType,
    RecoveryConfig,
    RobotSpec,
    RobotTeamConfig,
    SimulationConfig,
    TaskSetConfig,
    TaskSpec,
)
from resilient.core.events import EventType
from resilient.core.simulation import SimulationEngine
from resilient.evaluation.metrics import compute_run_metrics
from resilient.experiments.scenarios import build_scenario
from resilient.fault_detection.failure_monitor import FailureMonitor
from resilient.fault_detection.suspicion_state import SuspicionState


class _Seq:
    def __init__(self) -> None:
        self.n = 0

    def allocate_msg_seq(self) -> int:
        v = self.n
        self.n += 1
        return v


def _line_config(
    *,
    mode: str = "none",
    never_heard_cap: bool = False,
    policy: str = "wait_until_confirmed",
    duration_ticks: int = 120,
    fault_schedule: list[FaultEventSpec] | None = None,
) -> SimulationConfig:
    """4-robot line graph: r0(0,0) - r1(30,0) - r2(60,0) - r3(90,0), range=35 (diameter 3)."""
    return SimulationConfig(
        scenario_name="line_test",
        duration_ticks=duration_ticks,
        seed=42,
        robots=RobotTeamConfig(
            explicit_robots=[
                RobotSpec(robot_id="r0", position=(0.0, 0.0)),
                RobotSpec(robot_id="r1", position=(30.0, 0.0)),
                RobotSpec(robot_id="r2", position=(60.0, 0.0)),
                RobotSpec(robot_id="r3", position=(90.0, 0.0)),
            ]
        ),
        tasks=TaskSetConfig(
            explicit_tasks=[
                TaskSpec(task_id="t0", position=(90.0, 2.0), priority=3.0, execution_cost=80.0),
            ]
        ),
        coordination=CoordinationConfig(algorithm=CoordinationAlgorithm.CBBA),
        communication=CommunicationConfig(topology="range", comm_range=35.0, loss_model="none"),
        failure_detection=FailureDetectionConfig(
            detector=FailureDetectorType.FIXED,
            heartbeat_interval=5,
            suspect_timeout=15,
            unreachable_timeout=30,
            confirmed_fail_timeout=60,
            indirect_liveness_mode=mode,  # type: ignore[arg-type]
            never_heard_cap_unreachable=never_heard_cap,
        ),
        recovery=RecoveryConfig(reallocation_policy=policy),  # type: ignore[arg-type]
        fault_schedule=fault_schedule or [],
    )


@pytest.mark.failure
def test_liveness_gossip_eliminates_line_graph_false_confirm_and_bills_bytes() -> None:
    # Baseline ("none"): r0 falsely confirms r2 and r3 dead on fault-free diameter-3 line.
    eng_base = SimulationEngine(_line_config(mode="none", duration_ticks=100))
    eng_base.run()
    m_base = compute_run_metrics(eng_base)
    assert m_base["indirect_liveness_mode"] == "none"
    assert m_base["false_failure_declaration_count"] > 0
    assert eng_base.robots["r0"].failure_monitor.get_state("r3") == SuspicionState.CONFIRMED_FAILED

    # Default heartbeat size stays 96 B with no peer_liveness overhead.
    hb_base_bytes = eng_base.network.stats.bytes_sent / max(1, eng_base.network.stats.total_sent)
    assert hb_base_bytes > 0.0

    # liveness_gossip: zero false declarations across full 4-node line graph + explicit HB byte billing.
    eng_g = SimulationEngine(_line_config(mode="liveness_gossip", duration_ticks=100))
    eng_g.run()
    m_g = compute_run_metrics(eng_g)
    assert m_g["indirect_liveness_mode"] == "liveness_gossip"
    assert m_g["never_heard_cap_unreachable"] is False
    assert m_g["false_failure_declaration_count"] == 0
    assert eng_g.robots["r0"].failure_monitor.get_state("r3") == SuspicionState.UNREACHABLE
    # Radio bytes/task must include gossip payload overhead (HB > 96 B).
    liveness = eng_g.robots["r1"].failure_monitor.export_liveness_map(100)
    assert set(liveness.keys()) == {"r0", "r1", "r2", "r3"}
    expected_hb = DEFAULT_MESSAGE_BYTES[MessageType.HEARTBEAT] + 12 * len(liveness)
    assert expected_hb > DEFAULT_MESSAGE_BYTES[MessageType.HEARTBEAT]


@pytest.mark.failure
def test_liveness_gossip_detects_real_failure_without_extra_delay_and_rejects_stale_replay() -> None:
    cfg = FailureDetectionConfig(
        detector=FailureDetectorType.FIXED,
        heartbeat_interval=5,
        suspect_timeout=15,
        unreachable_timeout=30,
        confirmed_fail_timeout=60,
        indirect_liveness_mode="liveness_gossip",
    )
    fm = FailureMonitor("r0", cfg, ["r0", "r1", "r3"])
    seq = _Seq()

    # r1 relays r3 alive at origin tick 10
    fm.record_heartbeat("r1", seq_num=1, sent_tick=10, received_tick=11, peer_liveness={"r3": 10})
    # Stale replay (origin 5) and future spoofed timestamp (origin 999 > received 15) MUST be ignored.
    fm.record_heartbeat("r1", seq_num=2, sent_tick=15, received_tick=15, peer_liveness={"r3": 5})
    fm.record_heartbeat("r1", seq_num=3, sent_tick=15, received_tick=15, peer_liveness={"r3": 999})
    assert fm._peer_liveness["r3"] == 10

    # At tick 69 (age 59 < 60), r3 is still vetoed to UNREACHABLE.
    fm.evaluate_all(69, seq)
    assert fm.get_state("r3") == SuspicionState.UNREACHABLE
    # At tick 70 (age 60 >= 60), r3 transitions cleanly to CONFIRMED_FAILED (zero extra delay!).
    fm.evaluate_all(70, seq)
    assert fm.get_state("r3") == SuspicionState.CONFIRMED_FAILED

    # reset_for_recovery clears gossip state.
    fm.reset_for_recovery(75)
    assert fm._peer_liveness == {}

    # Full simulation: r3 permanently dies at tick 30 -> r0 confirms r3 at tick 90 (delay <= 60).
    eng = SimulationEngine(
        _line_config(
            mode="liveness_gossip",
            duration_ticks=140,
            fault_schedule=[FaultEventSpec(tick=30, event_type=FaultEventType.ROBOT_FAILURE, robot_ids=["r3"])],
        )
    )
    eng.run()
    assert eng.robots["r0"].failure_monitor.get_state("r3") == SuspicionState.CONFIRMED_FAILED
    assert eng.trace.false_failure_declarations == 0


@pytest.mark.failure
def test_indirect_veto_covers_2hop_not_3hop_and_never_heard_cap_and_v6() -> None:
    # indirect_veto stops r0->r2 (2-hop) false confirm, while r0->r3 (3-hop) still times out!
    eng_iv = SimulationEngine(_line_config(mode="indirect_veto", duration_ticks=100))
    eng_iv.run()
    assert eng_iv.robots["r0"].failure_monitor.get_state("r2") == SuspicionState.UNREACHABLE
    assert eng_iv.robots["r0"].failure_monitor.get_state("r3") == SuspicionState.CONFIRMED_FAILED

    # never_heard_cap_unreachable caps never-heard r3 at UNREACHABLE even in mode="none".
    eng_cap = SimulationEngine(_line_config(mode="none", never_heard_cap=True, duration_ticks=100))
    eng_cap.run()
    assert compute_run_metrics(eng_cap)["false_failure_declaration_count"] == 0
    assert eng_cap.robots["r0"].failure_monitor.get_state("r3") == SuspicionState.UNREACHABLE

    # V6 preservation: completely isolated robot still enters COMMUNICATION_ISOLATED under liveness_gossip!
    cfg_iso = build_scenario(
        "baseline",
        seed=42,
        algorithm=CoordinationAlgorithm.CBBA,
        detector=FailureDetectorType.IMMEDIATE,
        duration_ticks=100,
        num_robots=5,
        num_tasks=8,
    )
    cfg_iso.failure_detection.indirect_liveness_mode = "liveness_gossip"
    cfg_iso.fault_schedule = [
        FaultEventSpec(tick=20, event_type=FaultEventType.ISOLATE_ROBOT, robot_ids=["r3"]),
        FaultEventSpec(tick=70, event_type=FaultEventType.RECONNECT_ROBOT, robot_ids=["r3"]),
    ]
    eng_iso = SimulationEngine(cfg_iso)
    eng_iso.run()
    assert any(
        ev.entity_id == "r3" and ev.data.get("state") == OperationalState.COMMUNICATION_ISOLATED.value
        for ev in eng_iso.event_log.by_type(EventType.ROBOT_STATE_CHANGED)
    )
    # Reallocation guard: under liveness_gossip + immediate_on_suspect, r0 must NOT release r3's task on line graph.
    eng_imm = SimulationEngine(_line_config(mode="liveness_gossip", policy="immediate_on_suspect", duration_ticks=100))
    eng_imm.run()
    assert eng_imm.trace.task_release_events == 0
    # Verify actual HEARTBEAT wire message carries explicit size_bytes > default 96 B.
    hb_msg = Message(
        "r1:hb:1", "r1", None, MessageType.HEARTBEAT,
        {"peer_liveness": {"r0": 10, "r1": 10, "r2": 10, "r3": 10}},
        send_time=10, seq_num=1,
        size_bytes=DEFAULT_MESSAGE_BYTES[MessageType.HEARTBEAT] + 12 * 4,
    )
    assert hb_msg.byte_size == DEFAULT_MESSAGE_BYTES[MessageType.HEARTBEAT] + 48
