"""Failure detection, isolation, partition, stale assignment, and reconciliation tests."""

from __future__ import annotations

import pytest

from resilient.communication.message import MessageType
from resilient.core.configuration import (
    CoordinationAlgorithm,
    FailureDetectionConfig,
    FailureDetectorType,
    FaultEventSpec,
    FaultEventType,
    RobotSpec,
    TaskSpec,
)
from resilient.core.events import EventType
from resilient.core.simulation import SimulationEngine
from resilient.evaluation.metrics import compute_run_metrics
from resilient.experiments.scenarios import build_scenario
from resilient.fault_detection.adaptive_timeout import AdaptiveEWMADetector, PhiAccrualDetector
from resilient.fault_detection.failure_classifier import (
    EvidenceBasedFailureClassifier,
    FailureEvidence,
)
from resilient.fault_detection.failure_monitor import FailureMonitor
from resilient.fault_detection.heartbeat import HeartbeatTracker
from resilient.fault_detection.suspicion_state import SuspicionState
from resilient.recovery.handoff import HandoffProtocol
from resilient.recovery.reconciliation import TaskReconcileEntry, resolve_task_conflict
from resilient.recovery.task_lease import LeaseManager


class _Seq:
    def __init__(self) -> None:
        self.n = 0

    def allocate_msg_seq(self) -> int:
        v = self.n
        self.n += 1
        return v


@pytest.mark.failure
def test_delayed_and_out_of_order_heartbeats() -> None:
    tracker = HeartbeatTracker(heartbeat_interval=5, window_size=10)
    tracker.record_heartbeat("r1", seq_num=0, sent_tick=0, received_tick=1)
    tracker.record_heartbeat("r1", seq_num=2, sent_tick=10, received_tick=11)  # gap of seq 1
    assert tracker.get("r1") is not None and tracker.get("r1").gap_lost_count == 1  # type: ignore[union-attr]
    stats = tracker.record_heartbeat("r1", seq_num=1, sent_tick=5, received_tick=12)  # delayed, out-of-order!
    assert stats.gap_lost_count == 0  # D3: reconciled once late seq=1 arrived
    assert stats.out_of_order_count == 1
    assert stats.max_observed_delay == 7


@pytest.mark.failure
def test_adaptive_ewma_and_phi_accrual_behavior() -> None:
    tracker = HeartbeatTracker(heartbeat_interval=5, window_size=20)
    for k in range(1, 10):
        tracker.record_heartbeat("r1", seq_num=k, sent_tick=k * 5, received_tick=k * 5 + (k % 2))
    clean_stats = tracker.get("r1")
    ewma = AdaptiveEWMADetector(heartbeat_interval=5, margin_k=4.0)
    _, _, t_clean = ewma.compute_timeout(clean_stats)

    noisy_tracker = HeartbeatTracker(heartbeat_interval=5, window_size=20)
    for k in range(1, 10):
        noisy_tracker.record_heartbeat("r1", seq_num=k * 2, sent_tick=k * 10, received_tick=k * 10 + (k % 4) * 3)
    noisy_stats = noisy_tracker.get("r1")
    _, _, t_noisy = ewma.compute_timeout(noisy_stats)
    assert t_noisy > t_clean

    phi_det = PhiAccrualDetector(heartbeat_interval=5, min_samples=4)
    p_low, _, _, _ = phi_det.compute_phi(clean_stats, elapsed=5)
    p_high, _, _, _ = phi_det.compute_phi(clean_stats, elapsed=25)
    assert p_high > p_low


@pytest.mark.failure
def test_consensus_verifier_blocks_false_confirm_with_indirect_alive() -> None:
    cfg = FailureDetectionConfig(
        detector=FailureDetectorType.CONSENSUS,
        consensus_base_detector="fixed",
        heartbeat_interval=5,
        suspect_timeout=10,
        unreachable_timeout=20,
        confirmed_fail_timeout=30,
    )
    fm = FailureMonitor("r0", cfg, known_peers=["r1", "r2"])
    fm.record_heartbeat("r1", seq_num=0, sent_tick=0, received_tick=1)
    fm.record_heartbeat("r2", seq_num=0, sent_tick=0, received_tick=1)
    # r2 keeps reporting r1 as observed at tick 35 while r0 cannot reach r1 directly
    for t in range(5, 41, 5):
        fm.record_heartbeat("r2", seq_num=t // 5, sent_tick=t, received_tick=t + 1, observed_peers=["r1"])
    fm.evaluate_all(42, _Seq())
    assert fm.get_state("r1") == SuspicionState.UNREACHABLE


@pytest.mark.failure
def test_evidence_classifier_explicit_uncertainty_and_isolation() -> None:
    clf = EvidenceBasedFailureClassifier()
    full_ev = FailureEvidence(
        elapsed_since_heartbeat=60,
        expected_interval=5,
        sample_count=10,
        peer_loss_estimate=0.0,
        team_avg_loss_estimate=0.0,
        reachable_neighbor_count=4,
        fraction_peers_currently_unreachable=0.2,
        indirect_alive_reports=0,
        neighbor_failed_vote_fraction=0.8,
    )
    sparse_ev = FailureEvidence(elapsed_since_heartbeat=60, expected_interval=5, sample_count=0)
    r_full = clf.classify(full_ev)
    r_sparse = clf.classify(sparse_ev)
    assert r_sparse.uncertainty > r_full.uncertainty
    assert len(r_sparse.evidence_missing) > 0
    assert r_full.state == SuspicionState.CONFIRMED_FAILED

    indirect_ev = FailureEvidence(
        elapsed_since_heartbeat=60,
        expected_interval=5,
        sample_count=10,
        reachable_neighbor_count=3,
        indirect_alive_reports=1,
    )
    assert clf.classify(indirect_ev).state == SuspicionState.UNREACHABLE


@pytest.mark.failure
def test_handoff_and_lease_protocols() -> None:
    lm = LeaseManager(enabled=True, lease_duration=20, renew_interval=10, grace_period=5)
    lm.grant_or_renew("t0", "r0", epoch=0, tick=0)
    assert not lm.is_expired("t0", 24)
    assert lm.is_expired("t0", 26)

    hp = HandoffProtocol(enabled=True, timeout_ticks=10)
    req = hp.create_request(sender_id="r0", target_id="r1", task_id="t0", epoch=1, progress=3.5, tick=10, seq_num=0)
    ack = hp.create_ack(sender_id="r1", requester_id="r0", task_id="t0", epoch=1, accepted=True, tick=12, seq_num=0)
    assert req.msg_type == MessageType.HANDOFF_REQUEST
    consumed = hp.consume_ack(ack)
    assert consumed == ("t0", True, 1, 3.5)


@pytest.mark.failure
def test_reconciliation_rules_and_stale_yield() -> None:
    # Completed beats in-progress
    local = TaskReconcileEntry("t0", "IN_PROGRESS", "r0", 1, 4.0, 10, None, None)
    remote = TaskReconcileEntry("t0", "COMPLETED", "r1", 1, 5.0, 10, "r1", 22)
    oc = resolve_task_conflict(local, remote)
    assert oc.action == "record_completed" and oc.completed_by == "r1"

    # Both completed by different robots -> conflict explicitly flagged
    both_a = TaskReconcileEntry("t0", "COMPLETED", "r0", 1, 5.0, 10, "r0", 20)
    both_b = TaskReconcileEntry("t0", "COMPLETED", "r1", 1, 5.0, 10, "r1", 25)
    oc_dup = resolve_task_conflict(both_a, both_b)
    assert oc_dup.action == "conflict_both_completed" and oc_dup.completed_by == "r0"

    # Higher epoch overrides lower epoch active owner
    stale = TaskReconcileEntry("t0", "IN_PROGRESS", "r3", 0, 8.0, 5, None, None)
    fresh = TaskReconcileEntry("t0", "ASSIGNED", "r1", 1, 0.0, 50, None, None)
    oc_ep = resolve_task_conflict(stale, fresh)
    assert oc_ep.action == "yield_stale" and oc_ep.winning_owner == "r1" and oc_ep.winning_epoch == 1


@pytest.mark.failure
def test_scenario_d_temporary_disconnection_and_reconnection() -> None:
    cfg = build_scenario(
        "temporary_disconnection",
        seed=42,
        algorithm=CoordinationAlgorithm.CBBA,
        detector=FailureDetectorType.FIXED,
        duration_ticks=400,
        num_robots=6,
        num_tasks=15,
        reallocation_policy="wait_until_confirmed",
    )
    eng = SimulationEngine(cfg)
    eng.run()
    m = compute_run_metrics(eng)
    # R3 was isolated, NEVER permanently failed!
    assert not eng.robots["r3"].is_failed()
    assert m["messages_lost_partition"] > 0
    assert m["false_failure_declaration_count"] > 0
    assert m["fd_tp"] == 0
    assert m["fd_fp"] > 0
    assert m["task_completion_rate"] > 0.5
    assert eng.event_log.by_type(EventType.ROBOT_ISOLATED)
    assert eng.event_log.by_type(EventType.ROBOT_RECONNECTED)


@pytest.mark.failure
def test_scenario_e_permanent_failure_detected_and_reassigned() -> None:
    cfg = build_scenario(
        "permanent_failure",
        seed=42,
        algorithm=CoordinationAlgorithm.CBBA,
        detector=FailureDetectorType.FIXED,
        duration_ticks=450,
        num_robots=6,
        num_tasks=15,
    )
    eng = SimulationEngine(cfg)
    eng.run()
    m = compute_run_metrics(eng)
    assert eng.robots["r2"].is_failed()
    assert m["fd_tp"] > 0
    assert m["detection_delay_mean"] is not None
    assert m["task_completion_rate"] > 0.6


@pytest.mark.failure
def test_scenario_f_and_g_partition_and_heal() -> None:
    cfg_g = build_scenario(
        "reconnection",
        seed=11,
        algorithm=CoordinationAlgorithm.CBBA,
        detector=FailureDetectorType.CONSENSUS,
        duration_ticks=450,
        num_robots=6,
        num_tasks=16,
    )
    eng = SimulationEngine(cfg_g)
    eng.run()
    m = compute_run_metrics(eng)
    assert m["messages_lost_partition"] > 0
    assert eng.event_log.by_type(EventType.PARTITION_CREATED)
    assert eng.event_log.by_type(EventType.PARTITION_HEALED)
    assert len(eng.network.connected_components()) == 1


@pytest.mark.failure
def test_controlled_r3_task_c_duplicate_completion_audited() -> None:
    """Explicit test: R3 isolated while working on Task C; R1 reassigns & both may finish -> audited!"""
    cfg = build_scenario(
        "baseline",
        seed=1,
        algorithm=CoordinationAlgorithm.GREEDY,
        detector=FailureDetectorType.IMMEDIATE,
        duration_ticks=120,
        reallocation_policy="immediate_on_suspect",
    )
    cfg.robots.explicit_robots = [
        RobotSpec(robot_id="r1", position=(0.0, 0.0), speed=2.0, work_rate=1.0, capabilities=["survey"]),
        RobotSpec(robot_id="r3", position=(10.0, 0.0), speed=2.0, work_rate=1.0, capabilities=["survey"]),
    ]
    cfg.tasks.explicit_tasks = [
        TaskSpec(task_id="C", position=(10.0, 0.0), priority=5.0, execution_cost=30.0, estimated_duration=30.0, required_capabilities=["survey"]),
    ]
    cfg.fault_schedule = [
        FaultEventSpec(tick=2, event_type=FaultEventType.ISOLATE_ROBOT, robot_ids=["r3"]),
        FaultEventSpec(tick=90, event_type=FaultEventType.RECONNECT_ROBOT, robot_ids=["r3"]),
    ]
    eng = SimulationEngine(cfg)
    eng.run()
    # Task C must be completed and duplicate assignment/completion conflicts explicitly detected!
    gt_c = eng.task_manager.get("C")
    assert gt_c.state.value == "COMPLETED"
    assert eng.trace.duplicate_assignment_events >= 1
    assert eng.task_manager.duplicate_completion_count >= 1
    assert eng.event_log.by_type(EventType.DUPLICATE_COMPLETION)

