"""Phase 1A regression tests for ownership consistency (V1, V2, V3, V8)."""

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
    peers: tuple[str, ...] = ("r0", "r1", "r2", "r3"),
) -> tuple[DecisionEngine, RobotInternalState, BatteryModel]:
    cfg = SimulationConfig(
        duration_ticks=200,
        coordination=CoordinationConfig(algorithm=algorithm),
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
        position=(0.0, 0.0),
        capabilities=frozenset({"survey"}),
        local_tasks={k: v.clone() for k, v in tasks.items()},
    )
    battery = BatteryModel(capacity=200.0, level=200.0)
    return (de, state, battery)


def _cbba_msg(
    sender: str,
    task_id: str,
    owner: str | None,
    bid: float,
    epoch: int,
    tick: int,
    seq: int = 1,
) -> Message:
    return Message(
        msg_id=f"{sender}:cbba:{seq}",
        sender_id=sender,
        receiver_id=None,
        msg_type=MessageType.CBBA_CONSENSUS,
        payload={
            "winning_bids": {task_id: bid},
            "winning_agents": {task_id: owner},
            "timestamps": {sender: tick},
            "task_epochs": {task_id: epoch},
            "completed_tasks": {},
        },
        send_time=tick,
        seq_num=seq,
    )


@pytest.mark.integration
def test_v1_cbba_epoch_syncs_to_local_task_lease_and_assignment() -> None:
    """V1: accepted higher CBBA epoch must propagate to local_tasks, leases, and AssignmentManager."""
    t0 = Task("t0", (50.0, 0.0), priority=3.0, execution_cost=20.0)
    t1 = Task("t1", (60.0, 0.0), priority=3.0, execution_cost=20.0)
    de, st, bat = _make_engine("r1", {"t0": t0, "t1": t1})

    # Pre-seed an existing epoch-0 lease & assignment for t0, while t1 has neither yet.
    st.local_tasks["t0"].assign("r2", tick=1, epoch=0)
    de.leases.grant_or_renew("t0", "r2", epoch=0, tick=1)
    de.assignments.set_owner("t0", "r2", tick=1, epoch=0)

    # Higher-epoch ownership decision for both t0 (existing records) and t1 (no prior lease/assignment).
    msg = Message(
        msg_id="r0:cbba:1",
        sender_id="r0",
        receiver_id=None,
        msg_type=MessageType.CBBA_CONSENSUS,
        payload={
            "winning_bids": {"t0": 99.0, "t1": 99.0},
            "winning_agents": {"t0": "r0", "t1": "r0"},
            "timestamps": {"r0": 10},
            "task_epochs": {"t0": 1, "t1": 2},
            "completed_tasks": {},
        },
        send_time=10,
        seq_num=1,
    )
    de.step(st, bat, LocalObservation(tick=11, inbox_messages=(msg,)))

    assert de.allocator.get_task_epochs()["t0"] == 1
    assert st.local_tasks["t0"].epoch == 1
    assert st.local_tasks["t0"].owner_id == "r0"
    assert de.leases.leases["t0"].epoch == 1
    assert de.leases.leases["t0"].holder_id == "r0"
    assert de.assignments.records["t0"].epoch == 1
    assert de.assignments.records["t0"].owner_id == "r0"

    assert de.allocator.get_task_epochs()["t1"] == 2
    assert st.local_tasks["t1"].epoch == 2
    assert st.local_tasks["t1"].owner_id == "r0"
    assert de.leases.leases["t1"].epoch == 2
    assert de.leases.leases["t1"].holder_id == "r0"
    assert de.assignments.records["t1"].epoch == 2
    assert de.assignments.records["t1"].owner_id == "r0"

    # Released higher-epoch message must clear stale lease while keeping epoch aligned
    # before Step 4 re-bids t0 at the new epoch=3.
    rel_msg = _cbba_msg("r0", "t0", None, 0.0, epoch=3, tick=12, seq=2)
    de.allocator.handle_message(rel_msg, 13)
    de._sync_local_tasks_from_allocator(st, 13)
    assert st.local_tasks["t0"].epoch == 3
    assert "t0" not in de.leases.leases
    assert de.assignments.records["t0"].epoch == 3
    assert de.assignments.records["t0"].owner_id is None

    # After Step 4 runs, if r1 wins the released task, its new lease/assignment use epoch=3.
    de.step(st, bat, LocalObservation(tick=13, inbox_messages=()))
    assert st.local_tasks["t0"].epoch == 3
    assert st.local_tasks["t0"].owner_id == "r1"
    assert de.leases.leases["t0"].epoch == 3
    assert de.leases.leases["t0"].holder_id == "r1"
    assert de.assignments.records["t0"].epoch == 3
    assert de.assignments.records["t0"].owner_id == "r1"


@pytest.mark.integration
def test_v2_duplicate_release_cannot_clear_newer_epoch_bid() -> None:
    """V2: duplicate, stale, and post-reassignment releases must be idempotent no-ops."""
    t0 = Task("t0", (50.0, 0.0), priority=3.0, execution_cost=20.0)
    de, st, bat = _make_engine("r1", {"t0": t0})
    assert isinstance(de.allocator, CBBAAllocator)

    # r0 holds t0 at epoch=1 with bid=99.0.
    de.step(st, bat, LocalObservation(tick=11, inbox_messages=(_cbba_msg("r0", "t0", "r0", 99.0, 1, 10),)))
    assert de.allocator.consensus.winning_agents["t0"] == "r0"
    assert de.allocator.consensus.winning_bids["t0"] == pytest.approx(99.0)

    # Duplicate/post-reassignment release at epoch=1 must NOT wipe r0's bid.
    dup_rel = Message(
        "r3:rel:0", "r3", None, MessageType.TASK_UPDATE,
        {"task_id": "t0", "action": "release", "epoch": 1, "reason": "dup"},
        send_time=10, seq_num=0, epoch=1,
    )
    de.step(st, bat, LocalObservation(tick=12, inbox_messages=(dup_rel,)))
    assert de.allocator.consensus.winning_agents["t0"] == "r0"
    assert de.allocator.consensus.winning_bids["t0"] == pytest.approx(99.0)
    assert st.local_tasks["t0"].owner_id == "r0"
    assert st.local_tasks["t0"].epoch == 1

    # Stale release at epoch=0 must also be ignored.
    stale_rel = Message(
        "r3:rel:1", "r3", None, MessageType.TASK_UPDATE,
        {"task_id": "t0", "action": "release", "epoch": 0, "reason": "stale"},
        send_time=11, seq_num=1, epoch=0,
    )
    de.step(st, bat, LocalObservation(tick=13, inbox_messages=(stale_rel,)))
    assert de.allocator.consensus.winning_agents["t0"] == "r0"
    assert de.allocator.consensus.winning_bids["t0"] == pytest.approx(99.0)

    # Direct allocator call with same epoch must be idempotent.
    de.allocator.notify_task_released("t0", 1, 14)
    assert de.allocator.consensus.winning_agents["t0"] == "r0"
    assert de.allocator.consensus.winning_bids["t0"] == pytest.approx(99.0)

    # Self-owned task at epoch=1 must NOT yield on duplicate release at epoch=1.
    t_near = Task("t0", (0.0, 0.0), priority=3.0, execution_cost=50.0)
    de_s, st_s, bat_s = _make_engine("r1", {"t0": t_near})
    de_s.step(st_s, bat_s, LocalObservation(tick=11, inbox_messages=(_cbba_msg("r0", "t0", None, 0.0, 1, 10),)))
    assert st_s.active_task_id == "t0"
    de_s.step(st_s, bat_s, LocalObservation(tick=12, inbox_messages=(dup_rel,)))
    assert st_s.stale_yields == 0
    assert st_s.active_task_id == "t0"

    # A strictly newer release (epoch=2) MUST still release ownership cleanly.
    newer_rel = Message(
        "r3:rel:2", "r3", None, MessageType.TASK_UPDATE,
        {"task_id": "t0", "action": "release", "epoch": 2, "reason": "confirmed"},
        send_time=12, seq_num=2, epoch=2,
    )
    emitted: list[tuple[str, str | None, dict[str, object]]] = []
    de._handle_task_update(st, newer_rel, 15, emitted)
    assert st.local_tasks["t0"].state == TaskState.UNASSIGNED
    assert st.local_tasks["t0"].epoch == 2
    assert de.allocator.consensus.winning_agents["t0"] is None
    assert de.allocator.consensus.winning_bids["t0"] == 0.0
    assert de.assignments.records["t0"].epoch == 2
    assert de.assignments.records["t0"].owner_id is None


@pytest.mark.integration
def test_v3_stale_reconcile_cannot_override_higher_cbba_epoch() -> None:
    """V3: stale reconciliation must not overwrite newer CBBA ownership or zero its bid."""
    t0 = Task("t0", (50.0, 0.0), priority=3.0, execution_cost=20.0)
    de, st, bat = _make_engine("r1", {"t0": t0})
    assert isinstance(de.allocator, CBBAAllocator)

    de.step(st, bat, LocalObservation(tick=11, inbox_messages=(_cbba_msg("r0", "t0", "r0", 99.0, 1, 10),)))

    stale_rec = Message(
        "r2:rec:0", "r2", None, MessageType.RECONCILE_SYNC,
        {
            "entries": [{
                "task_id": "t0",
                "state": "IN_PROGRESS",
                "owner_id": "r2",
                "epoch": 0,
                "progress": 9.0,
                "assigned_at": 2,
                "completed_by": None,
                "completed_at": None,
            }]
        },
        send_time=12, seq_num=0,
    )
    de.step(st, bat, LocalObservation(tick=13, inbox_messages=(stale_rec,)))
    assert st.local_tasks["t0"].owner_id == "r0"
    assert st.local_tasks["t0"].epoch == 1
    assert de.allocator.consensus.winning_agents["t0"] == "r0"
    assert de.allocator.consensus.winning_bids["t0"] == pytest.approx(99.0)
    assert de.allocator.consensus.task_epochs["t0"] == 1

    # Direct force_yield_task with stale epoch or unchanged winner must preserve owner and bid.
    de.allocator.force_yield_task("t0", "r2", 0, 14)
    assert de.allocator.consensus.winning_agents["t0"] == "r0"
    assert de.allocator.consensus.winning_bids["t0"] == pytest.approx(99.0)
    assert de.allocator.consensus.task_epochs["t0"] == 1

    de.allocator.force_yield_task("t0", "r0", 1, 15)
    assert de.allocator.consensus.winning_agents["t0"] == "r0"
    assert de.allocator.consensus.winning_bids["t0"] == pytest.approx(99.0)


@pytest.mark.integration
def test_v8_late_task_completed_preserves_canonical_completer() -> None:
    """V8: completion must be monotonic under earliest (completed_at, completed_by)."""
    t0 = Task("t0", (0.0, 0.0), priority=3.0, execution_cost=1.0)
    de, st, bat = _make_engine("r0", {"t0": t0})
    assert isinstance(de.allocator, CBBAAllocator)

    de._mark_task_completed_local(st, "t0", "r0", 20)
    late_tc = Message(
        "r3:tc:0", "r3", None, MessageType.TASK_COMPLETED,
        {"task_id": "t0", "completed_by": "r3", "completed_at": 50, "epoch": 0},
        send_time=50, seq_num=0,
    )
    de.step(st, bat, LocalObservation(tick=51, inbox_messages=(late_tc,)))
    assert st.local_tasks["t0"].completed_by == "r0"
    assert st.local_tasks["t0"].completed_at == 20
    assert de.allocator.consensus.completed_tasks["t0"] == ("r0", 20)
    assert de.allocator.consensus.winning_agents["t0"] == "r0"
    assert de.assignments.records["t0"].owner_id == "r0"
    assert de.assignments.records["t0"].state == TaskState.COMPLETED.value

    # Earlier canonical completion arriving AFTER a later local completion must win across all stores.
    de_late, st_late, bat_late = _make_engine("r3", {"t0": t0})
    assert isinstance(de_late.allocator, CBBAAllocator)
    de_late._mark_task_completed_local(st_late, "t0", "r3", 50)
    earlier_tc = Message(
        "r0:tc:0", "r0", None, MessageType.TASK_COMPLETED,
        {"task_id": "t0", "completed_by": "r0", "completed_at": 20, "epoch": 0},
        send_time=20, seq_num=0,
    )
    de_late.step(st_late, bat_late, LocalObservation(tick=52, inbox_messages=(earlier_tc,)))
    assert st_late.local_tasks["t0"].completed_by == "r0"
    assert st_late.local_tasks["t0"].completed_at == 20
    assert de_late.allocator.consensus.completed_tasks["t0"] == ("r0", 20)
    assert de_late.allocator.consensus.winning_agents["t0"] == "r0"
    assert de_late.assignments.records["t0"].owner_id == "r0"
    assert ("r3", 50) in st_late.local_tasks["t0"].completion_claims
    assert ("r0", 20) in st_late.local_tasks["t0"].completion_claims

    # Same-tick tiebreak: lexicographically smaller robot_id ("r0" < "r3") wins.
    de_tie, st_tie, _ = _make_engine("r3", {"t0": t0})
    assert isinstance(de_tie.allocator, CBBAAllocator)
    de_tie._mark_task_completed_local(st_tie, "t0", "r3", 20)
    de_tie._mark_task_completed_local(st_tie, "t0", "r0", 20)
    assert st_tie.local_tasks["t0"].completed_by == "r0"
    assert de_tie.allocator.consensus.completed_tasks["t0"] == ("r0", 20)
    assert de_tie.assignments.records["t0"].owner_id == "r0"

    # Greedy parity: late completion cannot overwrite canonical completer.
    de_g, st_g, bat_g = _make_engine("r0", {"t0": t0}, algorithm=CoordinationAlgorithm.GREEDY)
    de_g._mark_task_completed_local(st_g, "t0", "r0", 20)
    de_g.step(st_g, bat_g, LocalObservation(tick=51, inbox_messages=(late_tc,)))
    assert st_g.local_tasks["t0"].completed_by == "r0"
    assert de_g.allocator.get_owner_beliefs()["t0"] == "r0"
    assert de_g.assignments.records["t0"].owner_id == "r0"
