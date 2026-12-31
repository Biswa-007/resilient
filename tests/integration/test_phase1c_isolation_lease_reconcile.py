"""Phase 1C regression tests for self-isolation (V6), delayed lease renewal (V7), and reconciliation state (V9)."""

from __future__ import annotations

import pytest

from resilient.agents.battery import BatteryModel
from resilient.agents.decision_engine import DecisionEngine
from resilient.agents.perception import LocalObservation
from resilient.agents.robot_state import OperationalState, RobotInternalState
from resilient.communication.message import Message, MessageType
from resilient.coordination.assignment_manager import AssignmentManager
from resilient.coordination.cbba import CBBAAllocator
from resilient.core.configuration import (
    CoordinationAlgorithm,
    FailureDetectionConfig,
    FailureDetectorType,
    FaultEventSpec,
    FaultEventType,
    SimulationConfig,
)
from resilient.core.events import EventType
from resilient.core.simulation import SimulationEngine
from resilient.experiments.scenarios import build_scenario
from resilient.fault_detection.failure_monitor import FailureMonitor
from resilient.recovery.handoff import HandoffProtocol
from resilient.recovery.reconciliation import ReconciliationEngine, ReconciliationOutcome
from resilient.recovery.task_lease import LeaseManager
from resilient.recovery.task_reallocation import TaskReallocationPolicy
from resilient.tasks.task import Task
from resilient.tasks.task_state import TaskState


def _make_engine(
    robot_id: str,
    tasks: dict[str, Task],
    *,
    fd_cfg: FailureDetectionConfig | None = None,
    policy: str = "wait_until_confirmed",
    lock_in_progress: bool = True,
    peers: tuple[str, ...] = ("r0", "r1", "r2", "r3"),
) -> tuple[DecisionEngine, RobotInternalState, BatteryModel]:
    cfg = SimulationConfig(duration_ticks=200)
    if fd_cfg is not None:
        cfg.failure_detection = fd_cfg
    cfg.coordination.cbba_lock_in_progress = lock_in_progress
    cfg.recovery.reallocation_policy = policy  # type: ignore[assignment]
    alloc = CBBAAllocator(robot_id, cfg.coordination)
    de = DecisionEngine(
        robot_id=robot_id,
        config=cfg,
        allocator=alloc,
        assignment_manager=AssignmentManager(robot_id),
        failure_monitor=FailureMonitor(robot_id, cfg.failure_detection, known_peers=list(peers)),
        lease_manager=LeaseManager(enabled=True),
        reallocation_policy=TaskReallocationPolicy(cfg.recovery.reallocation_policy),
        handoff=HandoffProtocol(enabled=True),
        reconciler=ReconciliationEngine(enabled=True),
    )
    state = RobotInternalState(
        robot_id=robot_id,
        position=(0.0, 0.0),
        capabilities=frozenset({"survey"}),
        local_tasks={k: v.clone() for k, v in tasks.items()},
    )
    battery = BatteryModel(capacity=200.0, level=200.0)
    return (de, state, battery)


def _hb(sender: str, seq: int, tick: int) -> Message:
    return Message(
        f"{sender}:hb:{seq}",
        sender,
        None,
        MessageType.HEARTBEAT,
        {"hb_seq": seq, "position": [0.0, 0.0], "operational_state": "ACTIVE", "observed_peers": []},
        send_time=tick,
        seq_num=seq,
    )


@pytest.mark.failure
@pytest.mark.parametrize(
    ("detector", "silence_ticks", "policy"),
    [
        (FailureDetectorType.IMMEDIATE, 10, "wait_until_confirmed"),
        (FailureDetectorType.ADAPTIVE_EWMA, 12, "wait_until_confirmed"),
        (FailureDetectorType.PHI_ACCRUAL, 12, "wait_until_confirmed"),
        (FailureDetectorType.FIXED, 15, "immediate_on_suspect"),
    ],
)
def test_v6_fast_detector_self_isolation_blocks_spurious_release(
    detector: FailureDetectorType,
    silence_ticks: int,
    policy: str,
) -> None:
    """V6: isolated robot must enter self-isolation before releasing healthy peers' tasks."""
    t0 = Task("t0", (50.0, 0.0), priority=3.0, execution_cost=20.0)
    fd_cfg = FailureDetectionConfig(
        detector=detector,
        heartbeat_interval=5,
        immediate_miss_multiplier=2,
        suspect_timeout=15,
        unreachable_timeout=30,
        confirmed_fail_timeout=60,
        adaptive_min_timeout=12,
        phi_min_samples=4,
        phi_confirm=6.0,
    )
    de, st, bat = _make_engine("r3", {"t0": t0}, fd_cfg=fd_cfg, policy=policy)

    # Establish steady heartbeat history so adaptive/phi detectors have samples.
    for seq, t in enumerate(range(5, 51, 5), start=1):
        de.step(st, bat, LocalObservation(tick=t, inbox_messages=tuple(_hb(p, seq, t) for p in ("r0", "r1", "r2"))))

    # r0 owns t0 at epoch=0.
    de.allocator.force_yield_task("t0", "r0", 0, 50)
    st.local_tasks["t0"].assign("r0", tick=50, epoch=0)

    # Complete silence across the team -> r3 must recognize self-isolation and emit NO TASK_RELEASED.
    check_tick = 50 + silence_ticks
    act = de.step(st, bat, LocalObservation(tick=check_tick, inbox_messages=()))
    assert de.failure_monitor.is_self_isolated(check_tick) is True
    assert st.operational_state == OperationalState.COMMUNICATION_ISOLATED
    assert not any(ev[0] == "TASK_RELEASED" for ev in act.emitted_events)
    assert st.local_tasks["t0"].epoch == 0

    # Reconnection (single peer heartbeat) clears self-isolation and moves r3 to RECOVERING.
    act_rec = de.step(st, bat, LocalObservation(tick=check_tick + 1, inbox_messages=(_hb("r1", 99, check_tick + 1),)))
    assert de.failure_monitor.is_self_isolated(check_tick + 1) is False
    assert any(
        ev[0] == "ROBOT_STATE_CHANGED" and ev[2].get("state") == OperationalState.RECOVERING.value
        for ev in act_rec.emitted_events
    )


@pytest.mark.failure
def test_v6_partial_connectivity_permanent_failure_and_partition() -> None:
    """V6 companion: partial connectivity and genuine permanent failure still allow release."""
    t0 = Task("t0", (50.0, 0.0), priority=3.0, execution_cost=20.0)
    fd_cfg = FailureDetectionConfig(
        detector=FailureDetectorType.IMMEDIATE,
        heartbeat_interval=5,
        immediate_miss_multiplier=2,
        suspect_timeout=15,
        unreachable_timeout=30,
        confirmed_fail_timeout=60,
    )
    de, st, bat = _make_engine("r0", {"t0": t0}, fd_cfg=fd_cfg)
    de.step(st, bat, LocalObservation(tick=50, inbox_messages=(_hb("r1", 1, 50), _hb("r2", 1, 50), _hb("r3", 1, 50))))
    de.allocator.force_yield_task("t0", "r2", 0, 50)
    st.local_tasks["t0"].assign("r2", tick=50, epoch=0)

    # r1 and r3 remain reachable while only r2 goes silent -> partial connectivity MUST allow release.
    act = de.step(st, bat, LocalObservation(tick=60, inbox_messages=(_hb("r1", 2, 60), _hb("r3", 2, 60))))
    assert de.failure_monitor.is_self_isolated(60) is False
    assert any(ev[0] == "TASK_RELEASED" and ev[1] == "t0" for ev in act.emitted_events)
    assert st.local_tasks["t0"].epoch == 1

    # Full simulation: isolated r3 under IMMEDIATE does not release peers' tasks; connected peers still recover.
    cfg_iso = build_scenario(
        "baseline", seed=42, algorithm=CoordinationAlgorithm.CBBA,
        detector=FailureDetectorType.IMMEDIATE, duration_ticks=120, num_robots=5, num_tasks=10,
    )
    cfg_iso.fault_schedule = [
        FaultEventSpec(tick=20, event_type=FaultEventType.ISOLATE_ROBOT, robot_ids=["r3"]),
        FaultEventSpec(tick=70, event_type=FaultEventType.RECONNECT_ROBOT, robot_ids=["r3"]),
    ]
    eng_iso = SimulationEngine(cfg_iso)
    eng_iso.run()
    assert not eng_iso.robots["r3"].is_failed()
    assert any(
        ev.entity_id == "r3" and ev.data.get("state") == OperationalState.COMMUNICATION_ISOLATED.value
        for ev in eng_iso.event_log.by_type(EventType.ROBOT_STATE_CHANGED)
    )
    # r3 must not have sent any TASK_UPDATE release while isolated (ticks 20..69).
    r3_iso_releases = [
        c for c in eng_iso.robots["r3"].state.comm_history
        if c.direction == "tx" and c.msg_type == MessageType.TASK_UPDATE.value and 20 <= c.tick < 70
    ]
    assert r3_iso_releases == []

    # Genuine permanent failure while r2 holds tasks still triggers detection, release & completion.
    # Pin failure at tick 25 (in default schedule tick=62, r2 finishes its last task at tick 60 once
    # the Phase 2 fix removes the spurious tick-1 RECONCILE_SYNC storm).
    cfg_fail = build_scenario(
        "permanent_failure", seed=42, algorithm=CoordinationAlgorithm.CBBA,
        detector=FailureDetectorType.IMMEDIATE, duration_ticks=250, num_robots=6, num_tasks=12,
    )
    cfg_fail.fault_schedule = [
        FaultEventSpec(tick=25, event_type=FaultEventType.ROBOT_FAILURE, robot_ids=["r2"])
    ]
    eng_fail = SimulationEngine(cfg_fail)
    eng_fail.run()
    assert eng_fail.event_log.by_type(EventType.TASK_RELEASED)
    assert all(t.state == TaskState.COMPLETED for t in eng_fail.task_manager.all_tasks())

    # Symmetric multi-node partition: each group retains healthy peers (not self-isolated).
    cfg_part = build_scenario(
        "network_partition", seed=7, algorithm=CoordinationAlgorithm.CBBA,
        detector=FailureDetectorType.IMMEDIATE, duration_ticks=120, num_robots=6, num_tasks=12,
    )
    eng_part = SimulationEngine(cfg_part)
    eng_part.run()
    assert eng_part.event_log.by_type(EventType.PARTITION_CREATED)
    assert eng_part.event_log.by_type(EventType.TASK_RELEASED)


@pytest.mark.failure
def test_v7_delayed_lease_renew_uses_send_time() -> None:
    """V7: LEASE_RENEW measures expiration from issuance send_time and rejects expired/stale/non-owner frames."""
    t0 = Task("t0", (50.0, 0.0), priority=3.0, execution_cost=20.0)
    de, st, bat = _make_engine("r0", {"t0": t0})
    st.local_tasks["t0"].assign("r2", tick=0, epoch=0)
    de.allocator.force_yield_task("t0", "r2", 0, 0)
    de.leases.grant_or_renew("t0", "r2", epoch=0, tick=0)  # expires_at=45, grace=10 -> expired >55

    # 1. Delayed renewal sent at tick=5 arriving at tick=50 sets expires_at=5+45=50 (NOT 95).
    delayed = Message("r2:lr:1", "r2", None, MessageType.LEASE_RENEW, {"task_id": "t0", "epoch": 0}, send_time=5, seq_num=1, epoch=0)
    de.step(st, bat, LocalObservation(tick=50, inbox_messages=(delayed,)))
    assert de.leases.leases["t0"].expires_at == 50
    assert de.leases.leases["t0"].last_renewed_tick == 5

    # 2. Duplicate renewal is idempotent.
    de.step(st, bat, LocalObservation(tick=51, inbox_messages=(delayed,)))
    assert de.leases.leases["t0"].expires_at == 50
    assert de.leases.leases["t0"].last_renewed_tick == 5

    # 3. Normal renewal extends from send_time, and out-of-order older renewal does not regress last_renewed_tick.
    normal = Message("r2:lr:2", "r2", None, MessageType.LEASE_RENEW, {"task_id": "t0", "epoch": 0}, send_time=40, seq_num=2, epoch=0)
    de.step(st, bat, LocalObservation(tick=52, inbox_messages=(normal,)))
    assert de.leases.leases["t0"].expires_at == 85
    assert de.leases.leases["t0"].last_renewed_tick == 40
    older_ooo = Message("r2:lr:0", "r2", None, MessageType.LEASE_RENEW, {"task_id": "t0", "epoch": 0}, send_time=20, seq_num=0, epoch=0)
    de.step(st, bat, LocalObservation(tick=53, inbox_messages=(older_ooo,)))
    assert de.leases.leases["t0"].expires_at == 85
    assert de.leases.leases["t0"].last_renewed_tick == 40

    # 4. Renewal from non-owner and stale epoch are rejected.
    non_owner = Message("r1:lr:0", "r1", None, MessageType.LEASE_RENEW, {"task_id": "t0", "epoch": 0}, send_time=53, seq_num=0, epoch=0)
    de.step(st, bat, LocalObservation(tick=54, inbox_messages=(non_owner,)))
    assert st.local_tasks["t0"].owner_id == "r2"
    assert de.leases.leases["t0"].holder_id == "r2"

    # 5. Renewal immediately before expiration (last grace tick: 95 <= 85+10) is accepted.
    on_boundary = Message("r2:lr:3", "r2", None, MessageType.LEASE_RENEW, {"task_id": "t0", "epoch": 0}, send_time=85, seq_num=3, epoch=0)
    de.step(st, bat, LocalObservation(tick=95, inbox_messages=(on_boundary,)))
    assert de.leases.leases["t0"].expires_at == 130
    assert de.leases.leases["t0"].last_renewed_tick == 85

    # 6. Delayed renewal arriving AFTER expiration (141 > 130+10) is rejected and does NOT extend lease.
    after_exp = Message("r2:lr:4", "r2", None, MessageType.LEASE_RENEW, {"task_id": "t0", "epoch": 0}, send_time=100, seq_num=4, epoch=0)
    de.step(st, bat, LocalObservation(tick=141, inbox_messages=(after_exp,)))
    assert de.leases.leases["t0"].expires_at == 130
    assert de.leases.leases["t0"].last_renewed_tick == 85

    # 7. Stale epoch renewal rejected once epoch advances (without clobbering current epoch-2 lease).
    st.local_tasks["t0"].epoch = 2
    de.allocator.force_yield_task("t0", "r2", 2, 140)
    de.leases.grant_or_renew("t0", "r2", 2, 140)
    stale_ep = Message("r2:lr:5", "r2", None, MessageType.LEASE_RENEW, {"task_id": "t0", "epoch": 1}, send_time=141, seq_num=5, epoch=1)
    de.step(st, bat, LocalObservation(tick=142, inbox_messages=(stale_ep,)))
    assert st.local_tasks["t0"].epoch == 2
    assert de.leases.leases["t0"].epoch == 2
    assert de.leases.leases["t0"].holder_id == "r2"
    assert de.leases.leases["t0"].last_renewed_tick == 140
    assert de.leases.leases["t0"].expires_at == 185


@pytest.mark.integration
def test_v9_same_owner_reconcile_preserves_in_progress_and_assigned_at() -> None:
    """V9: same-owner reconciliation preserves execution state and assigned_at; cross-owner transfer resets progress."""
    t0 = Task("t0", (0.0, 0.0), priority=3.0, execution_cost=20.0)
    de, st, bat = _make_engine("r0", {"t0": t0}, lock_in_progress=True)
    assert isinstance(de.allocator, CBBAAllocator)

    # 1. Same-owner progress update while ASSIGNED preserves ASSIGNED and original assigned_at.
    st.local_tasks["t0"].assign("r0", tick=1, epoch=0)
    de.assignments.set_owner("t0", "r0", tick=1, epoch=0, state=TaskState.ASSIGNED.value)
    de.allocator.force_yield_task("t0", "r0", 0, 1)
    de.allocator.consensus.winning_bids["t0"] = 25.0
    oc_assigned = ReconciliationOutcome("t0", "remote", "adopt_remote", "r0", 0, 2.5, "IN_PROGRESS")
    de._apply_reconciliation(st, oc_assigned, "r1", 5, [])
    assert st.local_tasks["t0"].state == TaskState.ASSIGNED
    assert st.local_tasks["t0"].assigned_at == 1
    assert st.local_tasks["t0"].progress == pytest.approx(2.5)
    assert de.assignments.records["t0"].assigned_tick == 1
    assert de.assignments.records["t0"].progress == pytest.approx(2.5)
    assert de.allocator.consensus.winning_bids["t0"] == pytest.approx(25.0)

    # 2. Same-owner progress update while IN_PROGRESS (and locked) preserves IN_PROGRESS, assigned_at, and lock.
    st.local_tasks["t0"].start("r0", tick=2)
    st.active_task_id = "t0"
    de.allocator.set_active_lock("t0")
    de.assignments.set_owner("t0", "r0", tick=1, epoch=0, state=TaskState.IN_PROGRESS.value)
    oc_prog = ReconciliationOutcome("t0", "remote", "adopt_remote", "r0", 0, 6.0, "IN_PROGRESS")
    de._apply_reconciliation(st, oc_prog, "r1", 8, [])
    assert st.local_tasks["t0"].state == TaskState.IN_PROGRESS
    assert st.local_tasks["t0"].assigned_at == 1
    assert st.local_tasks["t0"].progress == pytest.approx(6.0)
    assert de.allocator._active_locked_task == "t0"
    assert de.allocator.consensus.winning_bids["t0"] == pytest.approx(25.0)
    assert de.assignments.records["t0"].state == TaskState.IN_PROGRESS.value
    assert de.assignments.records["t0"].assigned_tick == 1

    # 3. Higher-epoch different-owner takeover transfers ownership, clears lock, and does NOT keep stale progress.
    emitted: list[tuple[str, str | None, dict[str, object]]] = []
    oc_takeover = ReconciliationOutcome("t0", "remote", "yield_stale", "r2", 1, 1.0, "ASSIGNED")
    de._apply_reconciliation(st, oc_takeover, "r2", 10, emitted)
    assert st.local_tasks["t0"].owner_id == "r2"
    assert st.local_tasks["t0"].epoch == 1
    assert st.local_tasks["t0"].state == TaskState.ASSIGNED
    assert st.local_tasks["t0"].assigned_at == 10
    assert st.local_tasks["t0"].progress == pytest.approx(1.0)
    assert st.active_task_id is None
    assert de.allocator._active_locked_task is None
    assert de.allocator.consensus.winning_agents["t0"] == "r2"
    assert de.leases.leases["t0"].holder_id == "r2"
    assert de.leases.leases["t0"].epoch == 1
    assert de.assignments.records["t0"].owner_id == "r2"
    assert de.assignments.records["t0"].epoch == 1
    assert any(ev[0] == "STALE_ASSIGNMENT_YIELDED" for ev in emitted)

    # 4. Reconciliation after completion does not regress completed task.
    de._mark_task_completed_local(st, "t0", "r2", 15)
    oc_after = ReconciliationOutcome("t0", "remote", "adopt_remote", "r3", 5, 0.0, "ASSIGNED")
    de._apply_reconciliation(st, oc_after, "r3", 16, [])
    assert st.local_tasks["t0"].state == TaskState.COMPLETED
    assert st.local_tasks["t0"].completed_by == "r2"
    assert st.local_tasks["t0"].completed_at == 15
