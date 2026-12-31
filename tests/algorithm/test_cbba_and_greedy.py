"""Algorithm correctness tests for CBBA (Choi et al. 2009) and Greedy allocation."""

from __future__ import annotations

import math

import pytest

from resilient.agents.battery import BatteryModel
from resilient.communication.message import Message
from resilient.coordination.base_allocator import compute_greedy_cost
from resilient.coordination.cbba import CBBAAllocator
from resilient.coordination.consensus import apply_cbba_table_1_rule
from resilient.coordination.greedy import GreedyAllocator
from resilient.core.configuration import (
    CoordinationAlgorithm,
    CoordinationConfig,
    CostFunctionConfig,
)
from resilient.tasks.task import Task


class _Seq:
    def __init__(self) -> None:
        self.n = 0

    def allocate_msg_seq(self) -> int:
        val = self.n
        self.n += 1
        return val


def _run_sync_cbba_rounds(
    allocs: dict[str, CBBAAllocator],
    positions: dict[str, tuple[float, float]],
    caps: dict[str, frozenset[str]],
    tasks: dict[str, Task],
    adjacency: dict[str, list[str]],
    max_rounds: int = 12,
) -> int:
    seqs = {rid: _Seq() for rid in allocs}
    bat = BatteryModel(capacity=1000.0, level=1000.0)
    for r in range(max_rounds):
        msgs: dict[str, Message] = {}
        for rid in sorted(allocs):
            allocs[rid].step(
                tick=r,
                robot_pos=positions[rid],
                robot_caps=caps[rid],
                speed=2.0,
                work_rate=1.0,
                battery=bat,
                known_tasks=tasks,
                active_task_id=None,
                completed_task_ids=set(),
                seq_allocator=seqs[rid],
            )
            msgs[rid] = allocs[rid].build_consensus_message(r, seqs[rid])

        any_change = False
        for rid in sorted(allocs):
            for nbr in adjacency[rid]:
                if allocs[rid].handle_message(msgs[nbr], r):
                    any_change = True
        if not any_change and r >= 2:
            return r + 1
    return max_rounds


@pytest.mark.algorithm
def test_cbba_table_1_rules_exhaustive_samples() -> None:
    # z_kj == k, z_ij == i: update iff higher bid (or tie with k < i)
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1", sender_id="r0", z_kj="r0", y_kj=5.0, z_ij="r1", y_ij=4.0, s_k={}, s_i={}
        )
        == "UPDATE"
    )
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1", sender_id="r0", z_kj="r0", y_kj=3.0, z_ij="r1", y_ij=4.0, s_k={}, s_i={}
        )
        == "LEAVE"
    )
    # Deterministic tie-break: r0 < r1
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1", sender_id="r0", z_kj="r0", y_kj=4.0, z_ij="r1", y_ij=4.0, s_k={}, s_i={}
        )
        == "UPDATE"
    )
    # z_kj == i, z_ij == k -> RESET
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1", sender_id="r0", z_kj="r1", y_kj=4.0, z_ij="r0", y_ij=4.0, s_k={}, s_i={}
        )
        == "RESET"
    )
    # z_kj == None, z_ij == k -> UPDATE (sender cleared own claim)
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1", sender_id="r0", z_kj=None, y_kj=0.0, z_ij="r0", y_ij=5.0, s_k={}, s_i={}
        )
        == "UPDATE"
    )
    # z_kj == m, z_ij == n: stale m relative to receiver resets
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1",
            sender_id="r0",
            z_kj="r2",
            y_kj=9.0,
            z_ij="r3",
            y_ij=2.0,
            s_k={"r2": 1, "r3": 5},
            s_i={"r2": 4, "r3": 2},
        )
        == "RESET"
    )
    # z_kj == m, z_ij == k: older timestamp resets
    assert (
        apply_cbba_table_1_rule(
            receiver_id="r1",
            sender_id="r0",
            z_kj="r2",
            y_kj=9.0,
            z_ij="r0",
            y_ij=2.0,
            s_k={"r2": 1},
            s_i={"r2": 4},
        )
        == "RESET"
    )


@pytest.mark.algorithm
def test_cbba_static_convergence_expected_winners() -> None:
    cfg = CoordinationConfig(algorithm=CoordinationAlgorithm.CBBA, cbba_max_bundle_size=3)
    positions = {"r0": (0.0, 0.0), "r1": (50.0, 0.0), "r2": (100.0, 0.0)}
    caps = {rid: frozenset({"survey"}) for rid in positions}
    tasks = {
        "t0": Task("t0", (2.0, 0.0), priority=3.0, execution_cost=5.0),
        "t1": Task("t1", (4.0, 0.0), priority=3.0, execution_cost=5.0),
        "t2": Task("t2", (49.0, 0.0), priority=3.0, execution_cost=5.0),
        "t3": Task("t3", (52.0, 0.0), priority=3.0, execution_cost=5.0),
        "t4": Task("t4", (98.0, 0.0), priority=3.0, execution_cost=5.0),
        "t5": Task("t5", (99.0, 0.0), priority=3.0, execution_cost=5.0),
    }
    allocs = {rid: CBBAAllocator(rid, cfg) for rid in positions}
    ring_adj = {"r0": ["r1", "r2"], "r1": ["r0", "r2"], "r2": ["r0", "r1"]}
    _run_sync_cbba_rounds(allocs, positions, caps, tasks, ring_adj)

    # Every agent must agree on identical winners and no duplicate assignments
    z0 = allocs["r0"].consensus.winning_agents
    for rid in ("r1", "r2"):
        assert allocs[rid].consensus.winning_agents == z0
    assert z0["t0"] == "r0" and z0["t1"] == "r0"
    assert z0["t2"] == "r1" and z0["t3"] == "r1"
    assert z0["t4"] == "r2" and z0["t5"] == "r2"

    # Re-run to verify determinism
    allocs_b = {rid: CBBAAllocator(rid, cfg) for rid in positions}
    _run_sync_cbba_rounds(allocs_b, positions, caps, tasks, ring_adj)
    assert allocs_b["r0"].consensus.winning_agents == z0
    assert allocs_b["r0"].path == allocs["r0"].path


@pytest.mark.algorithm
def test_cbba_bundle_release_cascade() -> None:
    cfg = CoordinationConfig(algorithm=CoordinationAlgorithm.CBBA, cbba_max_bundle_size=3)
    alloc = CBBAAllocator("r1", cfg)
    alloc.bundle = ["t0", "t1", "t2"]
    alloc.path = ["t0", "t1", "t2"]
    alloc.consensus.winning_agents = {"t0": "r0", "t1": "r1", "t2": "r1"}
    alloc.consensus.winning_bids = {"t0": 9.0, "t1": 5.0, "t2": 4.0}
    alloc._release_outbid_tasks()
    assert alloc.bundle == []
    assert alloc.path == []
    # t0 keeps external winner r0; t1 and t2 are reset to None/0.0
    assert alloc.consensus.winning_agents["t0"] == "r0"
    assert alloc.consensus.winning_agents["t1"] is None
    assert alloc.consensus.winning_bids["t1"] == 0.0
    assert alloc.consensus.winning_agents["t2"] is None


@pytest.mark.algorithm
def test_cbba_interruption_then_reconnection_converges() -> None:
    cfg = CoordinationConfig(algorithm=CoordinationAlgorithm.CBBA, cbba_max_bundle_size=2)
    positions = {"r0": (0.0, 0.0), "r1": (5.0, 0.0)}
    caps = {"r0": frozenset({"survey"}), "r1": frozenset({"survey"})}
    tasks = {
        "t0": Task("t0", (1.0, 0.0), priority=5.0, execution_cost=4.0),
        "t1": Task("t1", (4.0, 0.0), priority=5.0, execution_cost=4.0),
    }
    allocs = {rid: CBBAAllocator(rid, cfg) for rid in positions}

    # Disconnected phase: both claim t0 and t1 independently
    _run_sync_cbba_rounds(allocs, positions, caps, tasks, {"r0": [], "r1": []}, max_rounds=3)
    assert allocs["r0"].consensus.winning_agents["t0"] == "r0"
    assert allocs["r1"].consensus.winning_agents["t0"] == "r1"

    # Reconnect and verify convergence to unique winners
    _run_sync_cbba_rounds(allocs, positions, caps, tasks, {"r0": ["r1"], "r1": ["r0"]}, max_rounds=10)
    assert allocs["r0"].consensus.winning_agents == allocs["r1"].consensus.winning_agents
    assert allocs["r0"].consensus.winning_agents["t0"] == "r0"
    assert allocs["r0"].consensus.winning_agents["t1"] == "r1"


@pytest.mark.algorithm
def test_greedy_cost_and_claim_tiebreak() -> None:
    cfg = CostFunctionConfig(enforce_battery_constraint=True)
    bat_ok = BatteryModel(capacity=100.0, level=100.0)
    bat_low = BatteryModel(capacity=100.0, level=2.0)
    t_near = Task("t0", (5.0, 0.0), priority=2.0, execution_cost=5.0, required_capabilities=frozenset({"survey"}))
    t_far = Task("t1", (40.0, 0.0), priority=2.0, execution_cost=5.0, required_capabilities=frozenset({"survey"}))

    c_near = compute_greedy_cost(robot_pos=(0.0, 0.0), robot_caps=frozenset({"survey"}), battery=bat_ok, task=t_near, cfg=cfg)
    c_far = compute_greedy_cost(robot_pos=(0.0, 0.0), robot_caps=frozenset({"survey"}), battery=bat_ok, task=t_far, cfg=cfg)
    assert c_near < c_far
    assert math.isinf(
        compute_greedy_cost(robot_pos=(0.0, 0.0), robot_caps=frozenset({"inspect"}), battery=bat_ok, task=t_near, cfg=cfg)
    )
    assert math.isinf(
        compute_greedy_cost(robot_pos=(0.0, 0.0), robot_caps=frozenset({"survey"}), battery=bat_low, task=t_far, cfg=cfg)
    )

    g1 = GreedyAllocator("r1", CoordinationConfig(algorithm=CoordinationAlgorithm.GREEDY))
    seq = _Seq()
    assigned, msgs = g1.step(
        tick=0,
        robot_pos=(0.0, 0.0),
        robot_caps=frozenset({"survey"}),
        speed=2.0,
        work_rate=1.0,
        battery=bat_ok,
        known_tasks={"t0": t_near},
        active_task_id=None,
        completed_task_ids=set(),
        seq_allocator=seq,
    )
    assert assigned == ["t0"]
    assert len(msgs) == 1

    # Lower cost (or tied cost with smaller id r0) displaces r1
    tie_claim = Message(
        msg_id="r0:gr:0",
        sender_id="r0",
        receiver_id=None,
        msg_type=msgs[0].msg_type,
        payload={"task_id": "t0", "cost": msgs[0].payload["cost"], "epoch": 0},
        send_time=0,
        seq_num=0,
    )
    assert g1.handle_message(tie_claim, 1) is True
    assert g1.get_owner_beliefs()["t0"] == "r0"

