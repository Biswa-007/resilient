"""Phase 1B regression tests for handoff persistence (V4) and execution locking (V5)."""

from __future__ import annotations

import pytest

from resilient.agents.battery import BatteryModel
from resilient.agents.decision_engine import DecisionEngine
from resilient.agents.perception import LocalObservation
from resilient.agents.robot_state import RobotInternalState
from resilient.communication.message import Message, MessageType
from resilient.coordination.assignment_manager import AssignmentManager
from resilient.coordination.cbba import CBBAAllocator
from resilient.coordination.greedy import GreedyAllocator
from resilient.core.configuration import CoordinationAlgorithm, CoordinationConfig, SimulationConfig
from resilient.fault_detection.failure_monitor import FailureMonitor
from resilient.recovery.handoff import HandoffProtocol
from resilient.recovery.reconciliation import ReconciliationEngine
from resilient.recovery.task_lease import LeaseManager
from resilient.recovery.task_reallocation import TaskReallocationPolicy
from resilient.tasks.task import Task
from resilient.tasks.task_state import TaskState


def _make_engine(
    robot_id: str,
    tasks: dict[str, Task],
    *,
    algorithm: CoordinationAlgorithm = CoordinationAlgorithm.CBBA,
    lock_in_progress: bool = True,
    battery_level: float = 200.0,
    position: tuple[float, float] = (0.0, 0.0),
    capabilities: frozenset[str] = frozenset({"survey"}),
    peers: tuple[str, ...] = ("r0", "r1", "r2", "r3"),
) -> tuple[DecisionEngine, RobotInternalState, BatteryModel]:
    cfg = SimulationConfig(
        duration_ticks=200,
        coordination=CoordinationConfig(
            algorithm=algorithm,
            cbba_lock_in_progress=lock_in_progress,
        ),
    )
    alloc = (
        CBBAAllocator(robot_id, cfg.coordination)
        if algorithm == CoordinationAlgorithm.CBBA
        else GreedyAllocator(robot_id, cfg.coordination)
    )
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
        position=position,
        capabilities=capabilities,
        local_tasks={k: v.clone() for k, v in tasks.items()},
    )
    battery = BatteryModel(capacity=200.0, level=battery_level)
    return (de, state, battery)


def _cbba_msg(
    sender: str,
    bids: dict[str, float],
    agents: dict[str, str | None],
    epochs: dict[str, int],
    tick: int,
    seq: int = 1,
) -> Message:
    return Message(
        msg_id=f"{sender}:cbba:{seq}",
        sender_id=sender,
        receiver_id=None,
        msg_type=MessageType.CBBA_CONSENSUS,
        payload={
            "winning_bids": bids,
            "winning_agents": agents,
            "timestamps": {sender: tick},
            "task_epochs": epochs,
            "completed_tasks": {},
        },
        send_time=tick,
        seq_num=seq,
    )


@pytest.mark.failure
def test_v4_accepted_handoff_persists_in_cbba_bundle_and_executes() -> None:
    """V4: accepted handoff keeps task in receiver bundle/path, sets positive bid, and requester yields."""
    t0 = Task("t0", (0.0, 0.0), priority=3.0, execution_cost=20.0, required_capabilities=frozenset({"survey"}))
    de_r0, st_r0, bat_r0 = _make_engine("r0", {"t0": t0}, battery_level=20.0)
    de_r1, st_r1, bat_r1 = _make_engine("r1", {"t0": t0}, battery_level=200.0)
    assert isinstance(de_r0.allocator, CBBAAllocator)
    assert isinstance(de_r1.allocator, CBBAAllocator)

    # r0 owns t0 at epoch=0 and has progressed it to IN_PROGRESS.
    de_r0.step(st_r0, bat_r0, LocalObservation(tick=1, inbox_messages=()))
    de_r0.step(st_r0, bat_r0, LocalObservation(tick=2, inbox_messages=()))
    assert st_r0.local_tasks["t0"].state == TaskState.IN_PROGRESS
    prog_before = st_r0.local_tasks["t0"].progress

    # r1 initially sees r0 owning t0 at epoch=0 with high bid (so r1 would not pick t0 on its own).
    de_r1.step(
        st_r1, bat_r1,
        LocalObservation(tick=2, inbox_messages=(_cbba_msg("r0", {"t0": 99.0}, {"t0": "r0"}, {"t0": 0}, 2),)),
    )
    assert st_r1.active_task_id is None

    req = de_r0.handoff.create_request(
        sender_id="r0", target_id="r1", task_id="t0", epoch=0, progress=prog_before, tick=3, seq_num=10,
    )
    act_r1 = de_r1.step(st_r1, bat_r1, LocalObservation(tick=4, inbox_messages=(req,)))
    acks = [m for m in act_r1.outgoing_messages if m.msg_type == MessageType.HANDOFF_ACK]
    assert len(acks) == 1 and acks[0].payload["accepted"] is True

    # Receiver must keep consistent ownership, epoch, bundle/path, positive bid, and execute.
    assert st_r1.handoffs_received == 1
    assert st_r1.active_task_id == "t0"
    assert st_r1.local_tasks["t0"].owner_id == "r1"
    assert st_r1.local_tasks["t0"].epoch == 1
    assert de_r1.assignments.records["t0"].owner_id == "r1"
    assert de_r1.assignments.records["t0"].epoch == 1
    assert de_r1.leases.leases["t0"].holder_id == "r1"
    assert de_r1.leases.leases["t0"].epoch == 1
    assert "t0" in de_r1.allocator.bundle
    assert de_r1.allocator.path[0] == "t0"
    assert de_r1.allocator.consensus.winning_agents["t0"] == "r1"
    assert de_r1.allocator.consensus.task_epochs["t0"] == 1
    assert de_r1.allocator.consensus.winning_bids["t0"] > 0.0
    assert act_r1.work_task_id == "t0"
    assert st_r1.local_tasks["t0"].progress > prog_before

    # Requester yields cleanly on ACK; task is NOT dropped by both robots.
    act_r0 = de_r0.step(st_r0, bat_r0, LocalObservation(tick=5, inbox_messages=(acks[0],)))
    assert st_r0.handoffs_sent == 1
    assert st_r0.active_task_id is None
    assert "t0" not in de_r0.allocator.bundle
    assert st_r0.local_tasks["t0"].owner_id == "r1"
    assert st_r0.local_tasks["t0"].epoch == 1
    assert de_r0.assignments.records["t0"].owner_id == "r1"
    assert de_r0.assignments.records["t0"].epoch == 1
    assert any(ev[0] == "HANDOFF_COMPLETED" for ev in act_r0.emitted_events)


@pytest.mark.failure
def test_v4_handoff_rejected_duplicate_delayed_and_greedy() -> None:
    """V4 edge cases: rejection, duplicate ACK/request, delayed ACK after newer epoch, and Greedy."""
    t0 = Task("t0", (0.0, 0.0), priority=3.0, execution_cost=20.0, required_capabilities=frozenset({"survey"}))
    t_other = Task("t1", (1.0, 0.0), priority=5.0, execution_cost=10.0, required_capabilities=frozenset({"survey"}))

    # 1. Rejected handoff (target lacks required capability) leaves requester ownership intact.
    de_r0, st_r0, bat_r0 = _make_engine("r0", {"t0": t0}, battery_level=20.0)
    de_bad, st_bad, bat_bad = _make_engine("r1", {"t0": t0}, capabilities=frozenset({"inspect"}))
    de_r0.step(st_r0, bat_r0, LocalObservation(tick=1, inbox_messages=()))
    req = de_r0.handoff.create_request(
        sender_id="r0", target_id="r1", task_id="t0", epoch=0, progress=0.0, tick=2, seq_num=1,
    )
    act_bad = de_bad.step(st_bad, bat_bad, LocalObservation(tick=3, inbox_messages=(req,)))
    rej_ack = next(m for m in act_bad.outgoing_messages if m.msg_type == MessageType.HANDOFF_ACK)
    assert rej_ack.payload["accepted"] is False
    de_r0.step(st_r0, bat_r0, LocalObservation(tick=4, inbox_messages=(rej_ack,)))
    assert st_r0.handoffs_sent == 0
    assert st_r0.active_task_id == "t0"
    assert st_r0.local_tasks["t0"].owner_id == "r0"
    assert st_r0.local_tasks["t0"].epoch == 0

    # 2. Duplicate HANDOFF_REQUEST to acceptor is idempotent (no second epoch bump or count).
    de_r1, st_r1, bat_r1 = _make_engine("r1", {"t0": t0})
    de_r1.step(
        st_r1, bat_r1,
        LocalObservation(tick=2, inbox_messages=(_cbba_msg("r0", {"t0": 99.0}, {"t0": "r0"}, {"t0": 0}, 2),)),
    )
    dup_req = Message(
        "r0:ho:1", "r0", "r1", MessageType.HANDOFF_REQUEST,
        {"task_id": "t0", "epoch": 0, "progress": 0.0}, send_time=2, seq_num=1, epoch=0,
    )
    de_r1.step(st_r1, bat_r1, LocalObservation(tick=3, inbox_messages=(dup_req,)))
    act_dup = de_r1.step(st_r1, bat_r1, LocalObservation(tick=4, inbox_messages=(dup_req,)))
    dup_ack = next(m for m in act_dup.outgoing_messages if m.msg_type == MessageType.HANDOFF_ACK)
    assert dup_ack.payload["accepted"] is True
    assert st_r1.handoffs_received == 1
    assert st_r1.local_tasks["t0"].epoch == 1

    # 3. Duplicate ACK and delayed ACK after a newer ownership decision do not corrupt or crash.
    de_r2, st_r2, bat_r2 = _make_engine("r0", {"t0": t0}, battery_level=20.0)
    de_r2.step(st_r2, bat_r2, LocalObservation(tick=1, inbox_messages=()))
    de_r2.handoff.create_request(
        sender_id="r0", target_id="r1", task_id="t0", epoch=0, progress=0.0, tick=2, seq_num=5,
    )
    # Newer epoch=3 assignment to r2 supersedes r0's epoch=0 ownership before r1's ACK arrives.
    de_r2.step(
        st_r2, bat_r2,
        LocalObservation(tick=3, inbox_messages=(_cbba_msg("r2", {"t0": 99.0}, {"t0": "r2"}, {"t0": 3}, 3, seq=2),)),
    )
    stale_ack = Message(
        "r1:hoack:1", "r1", "r0", MessageType.HANDOFF_ACK,
        {"task_id": "t0", "epoch": 0, "accepted": True}, send_time=3, seq_num=1, epoch=0,
    )
    de_r2.step(st_r2, bat_r2, LocalObservation(tick=4, inbox_messages=(stale_ack, stale_ack)))
    assert st_r2.handoffs_sent == 0
    assert st_r2.local_tasks["t0"].owner_id == "r2"
    assert st_r2.local_tasks["t0"].epoch == 3

    # 4. Greedy parity: accepted handoff persists even when another task has better greedy cost.
    de_g, st_g, bat_g = _make_engine("r1", {"t0": t0, "t1": t_other}, algorithm=CoordinationAlgorithm.GREEDY)
    de_g.step(
        st_g, bat_g,
        LocalObservation(tick=1, inbox_messages=(
            Message("r0:gr:0", "r0", None, MessageType.GREEDY_CLAIM, {"task_id": "t0", "cost": -99.0, "epoch": 0}, send_time=1, seq_num=0),
            Message("r2:gr:0", "r2", None, MessageType.GREEDY_CLAIM, {"task_id": "t1", "cost": -99.0, "epoch": 0}, send_time=1, seq_num=1),
        )),
    )
    ho_g = Message(
        "r0:ho:9", "r0", "r1", MessageType.HANDOFF_REQUEST,
        {"task_id": "t0", "epoch": 0, "progress": 4.0}, send_time=2, seq_num=9, epoch=0,
    )
    de_g.step(st_g, bat_g, LocalObservation(tick=3, inbox_messages=(ho_g,)))
    assert st_g.active_task_id == "t0"
    assert st_g.local_tasks["t0"].owner_id == "r1"
    assert st_g.local_tasks["t0"].epoch == 1
    assert de_g.allocator.get_owner_beliefs()["t0"] == "r1"


@pytest.mark.algorithm
def test_v5_in_progress_lock_survives_same_epoch_outbid() -> None:
    """V5: cbba_lock_in_progress=True preserves IN_PROGRESS state, owner, and bundle on same-epoch outbid."""
    t0 = Task("t0", (0.0, 0.0), priority=3.0, execution_cost=50.0)
    de, st, bat = _make_engine("r3", {"t0": t0}, lock_in_progress=True)
    assert isinstance(de.allocator, CBBAAllocator)

    de.step(st, bat, LocalObservation(tick=1, inbox_messages=()))
    de.step(st, bat, LocalObservation(tick=2, inbox_messages=()))
    # Note: deliberately send same-epoch outbid right on tick 3 (immediately after Step 5 started IN_PROGRESS).
    assert st.local_tasks["t0"].state == TaskState.IN_PROGRESS
    assigned_at_before = st.local_tasks["t0"].assigned_at
    prog_before = st.local_tasks["t0"].progress

    outbid = _cbba_msg("r1", {"t0": 999.0}, {"t0": "r1"}, {"t0": 0}, tick=3, seq=5)
    act = de.step(st, bat, LocalObservation(tick=3, inbox_messages=(outbid,)))

    assert st.active_task_id == "t0"
    assert st.local_tasks["t0"].state == TaskState.IN_PROGRESS
    assert st.local_tasks["t0"].owner_id == "r3"
    assert st.local_tasks["t0"].assigned_at == assigned_at_before
    assert st.local_tasks["t0"].progress > prog_before
    assert de.allocator.consensus.winning_agents["t0"] == "r3"
    assert "t0" in de.allocator.bundle
    assert de.allocator.path[0] == "t0"
    assert act.work_task_id == "t0"
    assert de.assignments.detected_conflicts == []


@pytest.mark.algorithm
def test_v5_lock_same_owner_update_recovery_takeover_completion_and_disabled() -> None:
    """V5 companion cases: same-owner update, higher-epoch takeover + tail cleanup, completion, and unlocked mode."""
    t0 = Task("t0", (0.0, 0.0), priority=5.0, execution_cost=4.0)
    t1 = Task("t1", (5.0, 0.0), priority=3.0, execution_cost=10.0)
    de, st, bat = _make_engine("r3", {"t0": t0, "t1": t1}, lock_in_progress=True)
    assert isinstance(de.allocator, CBBAAllocator)

    de.step(st, bat, LocalObservation(tick=1, inbox_messages=()))
    de.step(st, bat, LocalObservation(tick=2, inbox_messages=()))
    assert st.local_tasks["t0"].state == TaskState.IN_PROGRESS
    assert set(de.allocator.bundle) == {"t0", "t1"}
    orig_assigned_at = st.local_tasks["t0"].assigned_at

    # 1. Same-owner consensus update preserves IN_PROGRESS and assigned_at.
    same_owner = _cbba_msg("r1", {"t0": 25.0}, {"t0": "r3"}, {"t0": 0}, tick=2, seq=1)
    de.step(st, bat, LocalObservation(tick=3, inbox_messages=(same_owner,)))
    assert st.local_tasks["t0"].state == TaskState.IN_PROGRESS
    assert st.local_tasks["t0"].assigned_at == orig_assigned_at

    # 2. Higher-epoch recovery takeover breaks lock and clears t0 + bundle tail (t1).
    takeover = _cbba_msg("r1", {"t0": 50.0, "t1": 0.0}, {"t0": "r1", "t1": "r3"}, {"t0": 1, "t1": 0}, tick=3, seq=2)
    de.allocator.handle_message(takeover, 4)
    de._sync_local_tasks_from_allocator(st, 4)
    assert de.allocator._active_locked_task is None
    assert de.allocator.bundle == []
    assert de.allocator.path == []
    assert st.local_tasks["t0"].owner_id == "r1"
    assert st.local_tasks["t0"].epoch == 1
    assert de.allocator.consensus.winning_agents["t1"] is None

    # 3. Task completion while locked clears active lock cleanly and records tombstone.
    de_c, st_c, bat_c = _make_engine("r3", {"t0": Task("t0", (0.0, 0.0), priority=5.0, execution_cost=3.0)}, lock_in_progress=True)
    assert isinstance(de_c.allocator, CBBAAllocator)
    de_c.step(st_c, bat_c, LocalObservation(tick=1, inbox_messages=()))
    de_c.step(st_c, bat_c, LocalObservation(tick=2, inbox_messages=()))
    act_done = de_c.step(st_c, bat_c, LocalObservation(tick=3, inbox_messages=()))
    assert act_done.completed_task_id == "t0"
    assert st_c.active_task_id is None
    assert de_c.allocator._active_locked_task is None
    assert "t0" in de_c.allocator.consensus.completed_tasks

    # 4. With cbba_lock_in_progress=False, same-epoch outbid still releases t0.
    de_u, st_u, bat_u = _make_engine("r3", {"t0": Task("t0", (0.0, 0.0), priority=5.0, execution_cost=50.0)}, lock_in_progress=False)
    assert isinstance(de_u.allocator, CBBAAllocator)
    de_u.step(st_u, bat_u, LocalObservation(tick=1, inbox_messages=()))
    de_u.step(st_u, bat_u, LocalObservation(tick=2, inbox_messages=()))
    de_u.step(st_u, bat_u, LocalObservation(tick=3, inbox_messages=(_cbba_msg("r1", {"t0": 999.0}, {"t0": "r1"}, {"t0": 0}, tick=3, seq=9),)))
    assert st_u.active_task_id is None
    assert de_u.allocator.consensus.winning_agents["t0"] == "r1"
