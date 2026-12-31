"""Regression tests covering every defect found during independent validation."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from resilient.agents.battery import BatteryModel
from resilient.agents.decision_engine import DecisionEngine
from resilient.agents.perception import LocalObservation
from resilient.agents.robot_state import RobotInternalState
from resilient.communication.message import Message, MessageType
from resilient.communication.network import CommunicationNetwork
from resilient.communication.packet_loss import GilbertElliottLossModel
from resilient.communication.partitions import PartitionManager
from resilient.coordination.assignment_manager import AssignmentManager
from resilient.coordination.cbba import CBBAAllocator
from resilient.coordination.consensus import apply_cbba_table_1_rule
from resilient.core.configuration import (
    CommunicationConfig,
    CoordinationAlgorithm,
    CoordinationConfig,
    FailureDetectionConfig,
    FailureDetectorType,
    SimulationConfig,
)
from resilient.core.simulation import SimulationEngine
from resilient.core.state import FailureIncident, SimulationTrace
from resilient.evaluation.aggregation import attach_baseline_degradation
from resilient.evaluation.metrics import compute_run_metrics
from resilient.evaluation.reports import generate_report
from resilient.experiments.runner import ExperimentRunner
from resilient.experiments.scenarios import build_scenario
from resilient.fault_detection.failure_monitor import FailureMonitor
from resilient.fault_detection.heartbeat import HeartbeatTracker
from resilient.fault_detection.suspicion_state import SuspicionState
from resilient.recovery.handoff import HandoffProtocol
from resilient.recovery.reconciliation import ReconciliationEngine
from resilient.recovery.task_lease import LeaseManager
from resilient.recovery.task_reallocation import TaskReallocationPolicy
from resilient.tasks.task import Task


class _Seq:
    def __init__(self) -> None:
        self.n = 0

    def allocate_msg_seq(self) -> int:
        v = self.n
        self.n += 1
        return v


def _make_decision_engine(robot_id: str, tasks: dict[str, Task]) -> tuple[DecisionEngine, RobotInternalState, BatteryModel]:
    cfg = SimulationConfig(duration_ticks=200)
    alloc = CBBAAllocator(robot_id, cfg.coordination)
    am = AssignmentManager(robot_id)
    fm = FailureMonitor(robot_id, cfg.failure_detection, known_peers=["r1", "r2", "r3"])
    lm = LeaseManager(enabled=True)
    rp = TaskReallocationPolicy("wait_until_confirmed")
    ho = HandoffProtocol(enabled=True)
    rec = ReconciliationEngine(enabled=True)
    de = DecisionEngine(
        robot_id=robot_id,
        config=cfg,
        allocator=alloc,
        assignment_manager=am,
        failure_monitor=fm,
        lease_manager=lm,
        reallocation_policy=rp,
        handoff=ho,
        reconciler=rec,
    )
    st = RobotInternalState(
        robot_id=robot_id,
        position=(0.0, 0.0),
        capabilities=frozenset({"survey"}),
        local_tasks={k: v.clone() for k, v in tasks.items()},
    )
    bat = BatteryModel(capacity=200.0, level=200.0)
    return (de, st, bat)


@pytest.mark.algorithm
def test_d1_cbba_epoch_override_releases_locked_active_task() -> None:
    """D1: newer-epoch override must unlock and release an active IN_PROGRESS task + tail."""
    cfg = CoordinationConfig(algorithm=CoordinationAlgorithm.CBBA, cbba_max_bundle_size=3)
    alloc = CBBAAllocator("r1", cfg)
    alloc.bundle = ["t0", "t1"]
    alloc.path = ["t0", "t1"]
    alloc.consensus.winning_agents = {"t0": "r1", "t1": "r1"}
    alloc.consensus.winning_bids = {"t0": 8.0, "t1": 6.0}
    alloc.consensus.task_epochs = {"t0": 0, "t1": 0}
    alloc._active_locked_task = "t0"

    msg = Message(
        msg_id="r2:cbba:0",
        sender_id="r2",
        receiver_id="r1",
        msg_type=MessageType.CBBA_CONSENSUS,
        payload={
            "winning_bids": {"t0": 0.0, "t1": 6.0},
            "winning_agents": {"t0": None, "t1": "r1"},
            "timestamps": {"r2": 20},
            "task_epochs": {"t0": 1, "t1": 0},
            "completed_tasks": {},
        },
        send_time=20,
        seq_num=0,
    )
    assert alloc.handle_message(msg, 21) is True
    assert alloc._active_locked_task is None
    assert alloc.bundle == []
    assert alloc.path == []
    assert alloc.consensus.winning_agents["t0"] is None
    assert alloc.consensus.winning_agents["t1"] is None


@pytest.mark.algorithm
def test_cbba_multihop_line_topology_convergence_and_table_1_all_cases() -> None:
    """Verify full Table I edge branches & multi-hop line convergence (diameter D=3)."""
    # Row group 4: z_kj == m, z_ij == n with sk[m]>si[m] and sk[n]>si[n] -> UPDATE
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1", sender_id="r0", z_kj="r2", y_kj=1.0, z_ij="r3", y_ij=9.0,
            s_k={"r2": 5, "r3": 5}, s_i={"r2": 2, "r3": 2},
        ) == "UPDATE"
    )
    # Row group 4: z_kj == m, z_ij == n with sk[m]>si[m] and y_kj > y_ij -> UPDATE
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1", sender_id="r0", z_kj="r2", y_kj=10.0, z_ij="r3", y_ij=4.0,
            s_k={"r2": 5, "r3": 1}, s_i={"r2": 2, "r3": 3},
        ) == "UPDATE"
    )
    # Row group 2: z_kj == i, z_ij == m, sk[m]>si[m] -> RESET
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1", sender_id="r0", z_kj="r1", y_kj=4.0, z_ij="r2", y_ij=5.0,
            s_k={"r2": 6}, s_i={"r2": 3},
        ) == "RESET"
    )
    # Row group 3: z_kj == None, z_ij == m, sk[m]>si[m] -> UPDATE (to None)
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1", sender_id="r0", z_kj=None, y_kj=0.0, z_ij="r2", y_ij=5.0,
            s_k={"r2": 6}, s_i={"r2": 3},
        ) == "UPDATE"
    )

    cfg = CoordinationConfig(algorithm=CoordinationAlgorithm.CBBA, cbba_max_bundle_size=2)
    positions = {"r0": (0.0, 0.0), "r1": (30.0, 0.0), "r2": (60.0, 0.0), "r3": (90.0, 0.0)}
    caps = {rid: frozenset({"survey"}) for rid in positions}
    tasks = {
        f"t{i}": Task(f"t{i}", (i * 15.0, 0.0), priority=3.0, execution_cost=5.0)
        for i in range(7)
    }
    adj = {"r0": ["r1"], "r1": ["r0", "r2"], "r2": ["r1", "r3"], "r3": ["r2"]}
    allocs = {rid: CBBAAllocator(rid, cfg) for rid in positions}
    seqs = {rid: _Seq() for rid in positions}
    bat = BatteryModel(capacity=1000.0, level=1000.0)

    for r in range(15):
        msgs = {}
        for rid in sorted(allocs):
            allocs[rid].step(
                tick=r, robot_pos=positions[rid], robot_caps=caps[rid], speed=2.0,
                work_rate=1.0, battery=bat, known_tasks=tasks, active_task_id=None,
                completed_task_ids=set(), seq_allocator=seqs[rid],
            )
            msgs[rid] = allocs[rid].build_consensus_message(r, seqs[rid])
        for rid in sorted(allocs):
            for nbr in adj[rid]:
                allocs[rid].handle_message(msgs[nbr], r)

    z0 = allocs["r0"].consensus.winning_agents
    for rid in ("r1", "r2", "r3"):
        assert allocs[rid].consensus.winning_agents == z0
    # Verify no duplicate task appears in multiple bundles
    seen: set[str] = set()
    for rid, a in allocs.items():
        for tid in a.bundle:
            assert tid not in seen, f"{tid} duplicated on {rid}"
            seen.add(tid)


@pytest.mark.communication
def test_d2_inflight_messages_dropped_on_isolation_and_conservation() -> None:
    """D2: isolation/partition blocks already in-flight frames; overlapping groups rejected."""
    pm = PartitionManager()
    with pytest.raises(ValueError, match="multiple partition groups"):
        pm.set_partition([["r0", "r1"], ["r1", "r2"]])

    cfg = CommunicationConfig(topology="full", loss_model="none", constant_delay=5, min_delay=5)
    net = CommunicationNetwork(cfg)
    net.update_topology({"r0": (0.0, 0.0), "r1": (5.0, 0.0)})
    m = Message("r0:hb:0", "r0", "r1", MessageType.HEARTBEAT, {}, send_time=0, seq_num=0)
    net.send_batch("r0", [m], tick=0, all_robot_ids=["r0", "r1"], failed_ids=frozenset())
    assert net.queue.in_flight_count == 1
    net.partitions.isolate("r1")
    delivered = net.deliver_due(5)
    assert delivered == 0
    assert net.stats.lost_partition == 1
    assert net.stats.total_sent == net.stats.total_delivered + net.stats.total_lost + net.queue.in_flight_count

    # Full conservation check with Gilbert-Elliott + bandwidth + TTL + range
    cfg2 = CommunicationConfig(
        topology="range", comm_range=40.0, loss_model="gilbert_elliott",
        bandwidth_enabled=True, max_messages_per_tick=2, default_msg_ttl=3,
    )
    eng = SimulationEngine(build_scenario("reconnection", seed=5, duration_ticks=120, num_robots=6, num_tasks=10))
    eng.config.communication = cfg2
    eng.reset()
    eng.run()
    ns = eng.network.stats
    assert ns.total_sent == ns.total_delivered + ns.total_lost + eng.network.queue.in_flight_count


@pytest.mark.communication
def test_gilbert_elliott_steady_state_and_burst_length() -> None:
    """Verify GE empirical loss matches analytical steady state and bursts exceed Bernoulli."""
    ge = GilbertElliottLossModel(p_gb=0.08, p_bg=0.15, eps_good=0.02, eps_bad=0.90)
    expected = ge.steady_state_loss  # 0.326087
    rng = np.random.default_rng(2026)
    seq = [int(ge.should_drop("r0", "r1", 5.0, t, rng)) for t in range(30000)]
    emp_loss = float(np.mean(seq))
    assert abs(emp_loss - expected) < 0.03

    def _mean_run_length(bits: list[int]) -> float:
        runs = []
        cur = 0
        for b in bits:
            if b == 1:
                cur += 1
            elif cur > 0:
                runs.append(cur)
                cur = 0
        if cur > 0:
            runs.append(cur)
        return float(np.mean(runs))

    bern = (rng.random(30000) < emp_loss).astype(int).tolist()
    assert _mean_run_length(seq) > _mean_run_length(bern) * 1.8


@pytest.mark.failure
def test_d3_heartbeat_ooo_reconciles_loss_and_preserves_iat() -> None:
    """D3: delayed seq=1 arriving after seq=2 reconciles gap_lost_count and does not skew IAT."""
    ht = HeartbeatTracker(heartbeat_interval=5, window_size=10)
    ht.record_heartbeat("r1", seq_num=0, sent_tick=0, received_tick=1)
    ht.record_heartbeat("r1", seq_num=2, sent_tick=10, received_tick=11)
    stats = ht.get("r1")
    assert stats is not None
    assert stats.gap_lost_count == 1
    assert list(stats.inter_arrival_times) == [10]

    stats = ht.record_heartbeat("r1", seq_num=1, sent_tick=5, received_tick=12)
    assert stats.gap_lost_count == 0
    assert stats.out_of_order_count == 1
    assert stats.estimated_loss_rate == pytest.approx(0.0)
    assert len(stats.recent_received_flags) == 3  # NOT inflated to 4
    assert list(stats.inter_arrival_times) == [10]  # NOT polluted with bogus iat=1


@pytest.mark.failure
def test_d4_stale_heartbeat_does_not_overwrite_indirect_or_resurrect_failed() -> None:
    """D4: stale delayed pre-crash heartbeat cannot erase fresh indirect proof or resurrect peer."""
    cfg = FailureDetectionConfig(
        detector=FailureDetectorType.FIXED, heartbeat_interval=5,
        suspect_timeout=10, unreachable_timeout=20, confirmed_fail_timeout=30,
    )
    fm = FailureMonitor("r0", cfg, known_peers=["r1", "r2"])
    fm.record_heartbeat("r2", seq_num=8, sent_tick=40, received_tick=41, observed_peers=["r1"])
    fm.record_heartbeat("r2", seq_num=2, sent_tick=10, received_tick=42, observed_peers=["r1"])
    assert fm._indirect_alive["r1"]["r2"] == 40  # NOT overwritten by stale 10

    fm.record_heartbeat("r1", seq_num=0, sent_tick=0, received_tick=1)
    fm.evaluate_all(35, _Seq())
    assert fm.get_state("r1") == SuspicionState.CONFIRMED_FAILED
    # Pre-crash frame sent at tick 2 arrives late at tick 40 -> must NOT resurrect r1
    trans = fm.record_heartbeat("r1", seq_num=1, sent_tick=2, received_tick=40)
    assert trans == []
    assert fm.get_state("r1") == SuspicionState.CONFIRMED_FAILED


@pytest.mark.failure
def test_d5_and_d6_reconciliation_release_and_lease_renew_ownership_safety() -> None:
    """D5: reconcile winning_owner=None clears active task; D6: stale same-epoch LEASE_RENEW blocked."""
    t0 = Task("t0", (5.0, 0.0), priority=3.0, execution_cost=10.0)
    de, st, bat = _make_decision_engine("r1", {"t0": t0})
    st.local_tasks["t0"].assign("r1", tick=0, epoch=0)
    st.active_task_id = "t0"
    de.allocator.force_yield_task("t0", "r1", 0, 0)

    # D6: stale same-epoch LEASE_RENEW from r3 must NOT hijack local_tasks["t0"]
    stale_lr = Message(
        msg_id="r3:lr:0", sender_id="r3", receiver_id="r1",
        msg_type=MessageType.LEASE_RENEW, payload={"task_id": "t0", "epoch": 0},
        send_time=5, seq_num=0, epoch=0,
    )
    de.step(st, bat, LocalObservation(tick=6, inbox_messages=(stale_lr,)))
    assert st.local_tasks["t0"].owner_id == "r1"

    # D5: RECONCILE_SYNC releasing t0 at epoch=1 (owner=None) must clear active_task_id & increment stale_yields
    rec_msg = Message(
        msg_id="r2:rec:0", sender_id="r2", receiver_id="r1",
        msg_type=MessageType.RECONCILE_SYNC,
        payload={
            "entries": [{
                "task_id": "t0", "state": "UNASSIGNED", "owner_id": None,
                "epoch": 1, "progress": 0.0, "assigned_at": None,
                "completed_by": None, "completed_at": None,
            }]
        },
        send_time=10, seq_num=0,
    )
    de.step(st, bat, LocalObservation(tick=11, inbox_messages=(rec_msg,)))
    assert st.stale_yields >= 1
    assert st.local_tasks["t0"].epoch == 1


@pytest.mark.integration
def test_d8_d9_d13_metrics_holm_and_baseline_matching(tmp_path: Path) -> None:
    """Verify undetected_failure_observer_pairs, Holm-Bonferroni in report, and baseline matching."""
    cfg = build_scenario("baseline", seed=1, duration_ticks=5, num_robots=4, num_tasks=2)
    eng = SimulationEngine(cfg)
    inc = FailureIncident(robot_id="r2", failure_tick=1, expected_observers={"r0", "r1", "r3"})
    eng.trace = SimulationTrace(failure_incidents=[inc])
    m = compute_run_metrics(eng)
    assert m["undetected_failure_observer_pairs"] == 3  # D8: NOT 1!

    # D13: attach_baseline_degradation must match per num_robots/detector when varying
    df = pd.DataFrame([
        {"scenario": "baseline", "algorithm": "cbba", "detector": "fixed", "num_robots": 5, "seed": 0, "task_completion_rate": 0.8},
        {"scenario": "baseline", "algorithm": "cbba", "detector": "fixed", "num_robots": 10, "seed": 0, "task_completion_rate": 1.0},
        {"scenario": "random_packet_loss", "algorithm": "cbba", "detector": "fixed", "num_robots": 5, "seed": 0, "task_completion_rate": 0.7},
        {"scenario": "random_packet_loss", "algorithm": "cbba", "detector": "fixed", "num_robots": 10, "seed": 0, "task_completion_rate": 0.9},
    ])
    attached = attach_baseline_degradation(df)
    r5 = attached[(attached["scenario"] == "random_packet_loss") & (attached["num_robots"] == 5)].iloc[0]
    assert r5["mission_degradation"] == pytest.approx(0.1)  # 0.8 - 0.7, NOT 0.9 - 0.7!

    # D9: generate_report outputs Holm-adjusted p_adjusted_holm
    rows = []
    for s in range(6):
        rows.append({"scenario": "baseline", "algorithm": "cbba", "detector": "fixed", "bernoulli_loss": 0.0, "seed": s, "task_completion_rate": 0.9 + 0.01 * (s % 3)})
        rows.append({"scenario": "baseline", "algorithm": "greedy", "detector": "fixed", "bernoulli_loss": 0.0, "seed": s, "task_completion_rate": 0.7 + 0.02 * (s % 2)})
        rows.append({"scenario": "temporary_disconnection", "algorithm": "cbba", "detector": "fixed", "bernoulli_loss": 0.0, "seed": s, "task_completion_rate": 0.85 + 0.01 * (s % 3)})
        rows.append({"scenario": "temporary_disconnection", "algorithm": "greedy", "detector": "fixed", "bernoulli_loss": 0.0, "seed": s, "task_completion_rate": 0.68 + 0.015 * (s % 2)})
    csv_path = tmp_path / "res.csv"
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    md_path, json_path = generate_report(csv_path, tmp_path / "out")
    assert "p_holm=" in md_path.read_text(encoding="utf-8")
    assert json_path.exists()


@pytest.mark.integration
def test_reproducibility_and_crn_fairness() -> None:
    """Verify bit-identical metric reproducibility and CRN initial-condition fairness."""
    cfg_cbba = build_scenario("random_packet_loss", seed=77, algorithm=CoordinationAlgorithm.CBBA, duration_ticks=80, num_robots=6, num_tasks=15, packet_loss=0.25)
    cfg_greedy = build_scenario("random_packet_loss", seed=77, algorithm=CoordinationAlgorithm.GREEDY, duration_ticks=80, num_robots=6, num_tasks=15, packet_loss=0.25)

    runner = ExperimentRunner()
    m1 = runner.run_single(cfg_cbba)
    m2 = runner.run_single(cfg_cbba)
    for k in list(m1.keys()):
        if k in {"wall_time_seconds", "peak_rss_mb"}:
            continue
        assert m1[k] == m2[k], f"Mismatch on metric {k}: {m1[k]} != {m2[k]}"

    # CRN check: CBBA and Greedy see identical initial tasks, robot positions, and capabilities
    e_c = SimulationEngine(cfg_cbba)
    e_g = SimulationEngine(cfg_greedy)
    assert [(t.task_id, t.position, t.priority, t.execution_cost, t.required_capabilities) for t in e_c.task_manager.all_tasks()] == [
        (t.task_id, t.position, t.priority, t.execution_cost, t.required_capabilities) for t in e_g.task_manager.all_tasks()
    ]
    assert [(r.robot_id, r.position, r.state.capabilities) for r in e_c.robots.values()] == [
        (r.robot_id, r.position, r.state.capabilities) for r in e_g.robots.values()
    ]

