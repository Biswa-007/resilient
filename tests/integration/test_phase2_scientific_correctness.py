"""Phase 2 scientific correctness, metrics integrity, determinism, and replay regression tests."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from resilient.agents.battery import BatteryModel
from resilient.agents.perception import LocalObservation
from resilient.agents.robot import RobotAgent
from resilient.agents.robot_state import OperationalState
from resilient.communication.bandwidth import BandwidthLimiter
from resilient.communication.message import Message, MessageType
from resilient.communication.network import CommunicationNetwork
from resilient.communication.partitions import PartitionManager
from resilient.coordination.assignment_manager import AssignmentManager
from resilient.coordination.cbba import CBBAAllocator
from resilient.coordination.consensus import apply_cbba_table_1_rule
from resilient.coordination.greedy import GreedyAllocator
from resilient.core.configuration import (
    CommunicationConfig,
    CoordinationAlgorithm,
    CoordinationConfig,
    CostFunctionConfig,
    FailureDetectorType,
    FaultEventSpec,
    FaultEventType,
    RobotSpec,
    SimulationConfig,
    TaskSpec,
)
from resilient.core.events import EventType
from resilient.core.simulation import SimulationEngine
from resilient.core.state import FailureIncident, RecoveryIncident
from resilient.environment.map import GridMap
from resilient.environment.obstacles import RectObstacle
from resilient.evaluation.aggregation import attach_baseline_degradation
from resilient.evaluation.metrics import compute_run_metrics, jains_fairness_index
from resilient.evaluation.reports import generate_report
from resilient.evaluation.statistics import (
    cohens_dz_paired,
    compare_independent,
    compare_paired,
    hedges_g,
    holm_bonferroni,
)
from resilient.experiments.batch_runner import BatchRunner
from resilient.experiments.scenarios import build_scenario
from resilient.recovery.reconciliation import ReconciliationOutcome
from resilient.tasks.task import Task
from resilient.tasks.task_state import TaskState
from resilient.visualization.replay import ReplayRecording
from resilient.visualization.state_manager import SimulationSessionManager, SimulationStatus


class _Seq:
    def __init__(self) -> None:
        self.n = 0

    def allocate_msg_seq(self) -> int:
        v = self.n
        self.n += 1
        return v


def _bat(level: float = 200.0, *, fail_on_empty: bool = False) -> BatteryModel:
    return BatteryModel(
        capacity=max(200.0, level),
        level=level,
        idle_drain_per_tick=0.0,
        move_drain_per_unit=0.04,
        work_drain_per_unit=0.06,
        radio_drain_per_msg=0.002,
        low_threshold_fraction=0.2,
        fail_on_empty=fail_on_empty,
    )


def _assert_o3_identities(metrics: dict[str, Any]) -> None:
    assert metrics["radio_tx_count"] == metrics["radio_tx_allowed"] + metrics["radio_tx_bw_dropped"]
    assert (
        metrics["radio_tx_bytes"]
        == metrics["radio_tx_allowed_bytes"] + metrics["radio_tx_bw_dropped_bytes"]
    )
    assert (
        metrics["total_messages"]
        == metrics["messages_lost_bandwidth"]
        + metrics["unreachable_at_send"]
        + metrics["messages_lost_channel"]
        + metrics["enqueued_pair_hops"]
    )
    assert (
        metrics["enqueued_pair_hops"]
        == metrics["messages_delivered"]
        + metrics["messages_lost_ttl"]
        + metrics["messages_lost_receiver_failed_at_delivery"]
        + metrics["messages_lost_partition_at_delivery"]
        + metrics["messages_in_flight_at_end"]
    )
    assert (
        metrics["total_messages"]
        == metrics["messages_delivered"]
        + metrics["messages_lost_total"]
        + metrics["messages_in_flight_at_end"]
    )


# ---------------------------------------------------------------------------
# Agent 1: CBBA, Greedy & AssignmentManager
# ---------------------------------------------------------------------------


@pytest.mark.algorithm
def test_cbba_table_1_all_17_cells() -> None:
    i, k, m, n = "r1", "r0", "r2", "r3"
    cases: list[tuple[str | None, float, str | None, float, dict[str, int], dict[str, int], str]] = [
        # z_kj == k
        (k, 10.0, i, 5.0, {}, {}, "UPDATE"),
        (k, 4.0, i, 5.0, {}, {}, "LEAVE"),
        (k, 5.0, i, 5.0, {}, {}, "UPDATE"),  # r0 < r1 tie-break
        (k, 1.0, k, 5.0, {}, {}, "UPDATE"),
        (k, 1.0, m, 5.0, {m: 6}, {m: 5}, "UPDATE"),
        (k, 10.0, m, 5.0, {m: 5}, {m: 6}, "UPDATE"),
        (k, 4.0, m, 5.0, {m: 5}, {m: 6}, "LEAVE"),
        (k, 1.0, None, 0.0, {}, {}, "UPDATE"),
        # z_kj == i
        (i, 10.0, i, 10.0, {}, {}, "LEAVE"),
        (i, 10.0, k, 10.0, {}, {}, "RESET"),
        (i, 10.0, m, 10.0, {m: 7}, {m: 5}, "RESET"),
        (i, 10.0, m, 10.0, {m: 5}, {m: 7}, "LEAVE"),
        (i, 10.0, None, 0.0, {}, {}, "LEAVE"),
        # z_kj == m
        (m, 10.0, i, 5.0, {m: 7}, {m: 5}, "UPDATE"),
        (m, 10.0, i, 5.0, {m: 5}, {m: 7}, "LEAVE"),
        (m, 4.0, i, 5.0, {m: 7}, {m: 5}, "LEAVE"),
        (m, 10.0, k, 5.0, {m: 7}, {m: 5}, "UPDATE"),
        (m, 10.0, k, 5.0, {m: 5}, {m: 7}, "RESET"),
        (m, 10.0, m, 5.0, {m: 7}, {m: 5}, "UPDATE"),
        (m, 10.0, m, 5.0, {m: 5}, {m: 7}, "LEAVE"),
        (m, 1.0, n, 5.0, {m: 7, n: 7}, {m: 5, n: 5}, "UPDATE"),
        (m, 10.0, n, 5.0, {m: 7, n: 5}, {m: 5, n: 7}, "UPDATE"),
        (m, 1.0, n, 5.0, {m: 5, n: 7}, {m: 7, n: 5}, "RESET"),
        (m, 1.0, n, 5.0, {m: 5, n: 7}, {m: 5, n: 5}, "LEAVE"),  # Literal Table I Row 17
        (m, 1.0, None, 0.0, {m: 7}, {m: 5}, "UPDATE"),
        (m, 1.0, None, 0.0, {m: 5}, {m: 7}, "LEAVE"),
        # z_kj == None
        (None, 0.0, i, 5.0, {}, {}, "LEAVE"),
        (None, 0.0, k, 5.0, {}, {}, "UPDATE"),
        (None, 0.0, m, 5.0, {m: 7}, {m: 5}, "UPDATE"),
        (None, 0.0, m, 5.0, {m: 5}, {m: 7}, "LEAVE"),
        (None, 0.0, None, 0.0, {}, {}, "LEAVE"),
    ]
    for z_kj, y_kj, z_ij, y_ij, s_k, s_i, expected in cases:
        got = apply_cbba_table_1_rule(
            receiver_id=i, sender_id=k, z_kj=z_kj, y_kj=y_kj, z_ij=z_ij, y_ij=y_ij, s_k=s_k, s_i=s_i
        )
        assert got == expected, f"Mismatch for {(z_kj, y_kj, z_ij, y_ij, s_k, s_i)}: got {got} != {expected}"


@pytest.mark.algorithm
def test_cbba_non_fifo_stale_sender_message_ignored() -> None:
    cfg = CoordinationConfig(algorithm=CoordinationAlgorithm.CBBA)

    def _msg(z: str | None, y: float, send_time: int, epoch: int = 0) -> Message:
        return Message(
            f"r0:{send_time}:{z}:{y}",
            "r0",
            "r1",
            MessageType.CBBA_CONSENSUS,
            {
                "winning_bids": {"t0": y},
                "winning_agents": {"t0": z},
                "timestamps": {"r0": send_time},
                "task_epochs": {"t0": epoch},
                "completed_tasks": {},
            },
            send_time=send_time,
            seq_num=send_time,
        )

    # (a) Released claim at t=6 cannot be resurrected by delayed t=5 claim
    a1 = CBBAAllocator("r1", cfg)
    a1.handle_message(_msg(None, 0.0, 6), tick=6)
    a1.handle_message(_msg("r0", 10.0, 5), tick=7)
    assert a1.consensus.winning_agents["t0"] is None
    assert a1.consensus.winning_bids["t0"] == 0.0

    # (b) Live claim at t=6 cannot be wiped by delayed t=5 None
    a2 = CBBAAllocator("r1", cfg)
    a2.handle_message(_msg("r0", 8.0, 6), tick=6)
    a2.handle_message(_msg(None, 0.0, 5), tick=7)
    assert a2.consensus.winning_agents["t0"] == "r0"
    assert a2.consensus.winning_bids["t0"] == 8.0

    # (c) Newer bid at t=6 cannot be overwritten by delayed t=5 higher bid
    a3 = CBBAAllocator("r1", cfg)
    a3.handle_message(_msg("r0", 7.0, 6), tick=6)
    a3.handle_message(_msg("r0", 10.0, 5), tick=7)
    assert a3.consensus.winning_bids["t0"] == 7.0

    # (d) Strictly newer epoch (ek > ei) from older send_time STILL applies
    a3.handle_message(_msg("r0", 3.0, 4, epoch=1), tick=8)
    assert a3.consensus.task_epochs["t0"] == 1
    assert a3.consensus.winning_bids["t0"] == 3.0


@pytest.mark.algorithm
def test_cbba_remove_earlier_bundle_task_preserves_locked_in_progress() -> None:
    cfg = SimulationConfig(
        coordination=CoordinationConfig(
            algorithm=CoordinationAlgorithm.CBBA,
            cbba_max_bundle_size=3,
            cbba_lock_in_progress=True,
        ),
        robots=SimulationConfig().robots.model_copy(update={"task_reach_radius": 2.0}),
    )
    t0 = Task("t0", (50.0, 0.0), priority=10.0, execution_cost=5.0)
    t1 = Task("t1", (1.0, 0.0), priority=5.0, execution_cost=5.0)
    t2 = Task("t2", (0.5, 0.0), priority=9.0, execution_cost=5.0)
    agent = RobotAgent(
        robot_id="r0",
        initial_position=(0.0, 0.0),
        speed=1.0,
        work_rate=1.0,
        task_reach_radius=2.0,
        capabilities=["survey"],
        battery=_bat(),
        config=cfg,
        known_peer_ids=["r0", "r1"],
        initial_tasks={"t0": t0, "t1": t1},
    )
    agent.step(LocalObservation(tick=0, inbox_messages=()))
    assert agent.state.local_tasks["t1"].state == TaskState.IN_PROGRESS
    assert agent.state.active_task_id == "t1"
    assert isinstance(agent.allocator, CBBAAllocator)
    assert agent.allocator.bundle == ["t0", "t1"] and agent.allocator.path == ["t1", "t0"]

    tomb = Message(
        "r1:tc:0",
        "r1",
        "r0",
        MessageType.TASK_COMPLETED,
        {"task_id": "t0", "completed_by": "r1", "completed_at": 0},
        send_time=0,
        seq_num=0,
    )
    agent.step(LocalObservation(tick=1, inbox_messages=(tomb,), discovered_tasks=(t2,)))
    assert agent.state.local_tasks["t1"].state == TaskState.IN_PROGRESS
    assert agent.state.local_tasks["t1"].owner_id == "r0"
    assert agent.state.active_task_id == "t1"
    assert agent.allocator.path[0] == "t1"


@pytest.mark.algorithm
def test_cbba_force_yield_respects_max_bundle_and_lock() -> None:
    cfg = CoordinationConfig(
        algorithm=CoordinationAlgorithm.CBBA,
        cbba_max_bundle_size=2,
        cbba_lock_in_progress=True,
    )
    alloc = CBBAAllocator("r0", cfg)
    tasks = {
        "ta": Task("ta", (1.0, 0.0), priority=5.0, execution_cost=2.0),
        "tb": Task("tb", (2.0, 0.0), priority=4.0, execution_cost=2.0),
        "tc": Task("tc", (3.0, 0.0), priority=3.0, execution_cost=2.0),
    }
    alloc.step(
        tick=0,
        robot_pos=(0.0, 0.0),
        robot_caps=frozenset(),
        speed=1.0,
        work_rate=1.0,
        battery=_bat(),
        known_tasks={"ta": tasks["ta"], "tb": tasks["tb"]},
        active_task_id=None,
        completed_task_ids=set(),
        seq_allocator=_Seq(),
    )
    alloc.set_active_lock("ta")
    alloc.force_yield_task("tc", "r0", 1, 1)
    assert len(alloc.bundle) <= 2
    assert alloc.path[0] == "ta"
    alloc.step(
        tick=1,
        robot_pos=(0.0, 0.0),
        robot_caps=frozenset(),
        speed=1.0,
        work_rate=1.0,
        battery=_bat(),
        known_tasks=tasks,
        active_task_id="ta",
        completed_task_ids=set(),
        seq_allocator=_Seq(),
    )
    assert len(alloc.bundle) <= 2
    assert alloc.path[0] == "ta"
    assert math.isfinite(
        alloc.score_path(
            path=alloc.path,
            robot_pos=(0.0, 0.0),
            robot_caps=frozenset(),
            speed=1.0,
            work_rate=1.0,
            battery=_bat(),
            known_tasks=tasks,
            current_tick=1,
        )
    )
    assert alloc.consensus.winning_bids["tc"] > 0.0


@pytest.mark.algorithm
@pytest.mark.xfail(
    strict=True,
    reason="A1-D1 known limitation: uncapped time-discounted CBBA score violates DMG even at cbba_travel_cost_weight=0.0 (period-4 cycle)",
)
def test_cbba_dmg_period4_cycle_documented() -> None:
    cfg = CoordinationConfig(
        algorithm=CoordinationAlgorithm.CBBA,
        cbba_max_bundle_size=4,
        cost=CostFunctionConfig(
            discount_factor=0.995,
            cbba_travel_cost_weight=0.0,
            enforce_deadlines=False,
            enforce_battery_constraint=False,
        ),
    )
    positions = {
        "r0": (31.133655616204308, 19.779295507081606),
        "r1": (44.36933267259761, 24.754194933291174),
        "r2": (48.35820708872799, 22.43119613004873),
    }
    tasks = {
        "t0": Task("t0", (2.894964676262679, 30.951148869119987), priority=5.115237442031045, execution_cost=11.955366208449883),
        "t1": Task("t1", (29.052675838337297, 38.16899246980488), priority=5.171056513042693, execution_cost=22.968068603055077),
        "t2": Task("t2", (51.263163799168574, 49.66780098791698), priority=4.032284017649448, execution_cost=8.227832436202823),
        "t3": Task("t3", (51.49710323000076, 13.508625409126518), priority=1.6841245527782989, execution_cost=13.82913661732599),
        "t4": Task("t4", (22.13557237509772, 47.99113419314354), priority=6.084841897898373, execution_cost=20.32846486047333),
        "t5": Task("t5", (45.1438339780202, 44.452600688487955), priority=3.6185547056055696, execution_cost=3.1226994046642345),
    }
    allocs = {rid: CBBAAllocator(rid, cfg) for rid in positions}
    seqs = {rid: _Seq() for rid in positions}
    converged = False
    for r in range(25):
        msgs: list[Message] = []
        for rid in sorted(positions):
            allocs[rid].step(
                tick=r,
                robot_pos=positions[rid],
                robot_caps=frozenset(),
                speed=1.0,
                work_rate=1.0,
                battery=_bat(),
                known_tasks=tasks,
                active_task_id=None,
                completed_task_ids=set(),
                seq_allocator=seqs[rid],
            )
            msgs.append(allocs[rid].build_consensus_message(r, seqs[rid]))
        any_change = False
        for rid in sorted(positions):
            for m in msgs:
                if m.sender_id != rid and allocs[rid].handle_message(m, r):
                    any_change = True
        if not any_change:
            converged = True
            break
    assert converged


@pytest.mark.algorithm
def test_cbba_and_greedy_release_and_tombstone_guards() -> None:
    cfg_c = CoordinationConfig(algorithm=CoordinationAlgorithm.CBBA)
    c = CBBAAllocator("r0", cfg_c)
    c.notify_task_completed("t0", "r0", 5)
    c.notify_task_released("t0", 1, 6)
    assert c.consensus.winning_agents["t0"] == "r0"
    assert "t0" in c.consensus.completed_tasks
    assert c.consensus.task_epochs["t0"] == 0

    # No empty ("", 0) tombstone poisoning in _purge_invalid_tasks
    c._purge_invalid_tasks({"t9": Task("t9", (0.0, 0.0), priority=1.0, execution_cost=1.0)}, {"t9"})
    assert "t9" not in c.consensus.completed_tasks

    # Greedy A1-D8
    cfg_g = CoordinationConfig(algorithm=CoordinationAlgorithm.GREEDY)
    g = GreedyAllocator("r0", cfg_g)
    g.notify_task_completed("t0", "r0", 5)
    g.notify_task_released("t0", 1, 6)
    assert g.get_owner_beliefs()["t0"] == "r0"
    assert g.get_task_epochs().get("t0", 0) == 0


@pytest.mark.algorithm
def test_greedy_d6_d7_d9_and_assignment_manager_d10() -> None:
    cfg_g = CoordinationConfig(
        algorithm=CoordinationAlgorithm.GREEDY,
        cost=CostFunctionConfig(enforce_deadlines=True),
    )
    g = GreedyAllocator("r0", cfg_g)
    tg = Task("tg", (20.0, 0.0), priority=3.0, execution_cost=5.0)
    g.step(
        tick=0, robot_pos=(0.0, 0.0), robot_caps=frozenset(), speed=1.0, work_rate=1.0,
        battery=_bat(), known_tasks={"tg": tg}, active_task_id=None, completed_task_ids=set(), seq_allocator=_Seq(),
    )
    init_cost = g._current_cost
    g.step(
        tick=1, robot_pos=(19.0, 0.0), robot_caps=frozenset(), speed=1.0, work_rate=1.0,
        battery=_bat(), known_tasks={"tg": tg}, active_task_id=None, completed_task_ids=set(), seq_allocator=_Seq(),
    )
    moved_cost = g._current_cost
    assert moved_cost < init_cost
    worse_peer = Message(
        "r1:gr:0", "r1", None, MessageType.GREEDY_CLAIM,
        {"task_id": "tg", "cost": (moved_cost + init_cost) / 2.0, "epoch": 0}, send_time=1, seq_num=0,
    )
    # A1-D6: refreshed _claim_costs blocks false preemption
    assert g.handle_message(worse_peer, 1) is False
    assert g.get_owner_beliefs()["tg"] == "r0"

    # A1-D9: force_yield_task clears old self-owned task belief
    g.force_yield_task("tb", "r0", 1, 2)
    assert g.get_owner_beliefs()["tb"] == "r0"
    assert g.get_owner_beliefs()["tg"] is None

    # A1-D7: releases task whose cost becomes infinite (deadline impossible)
    g2 = GreedyAllocator("r0", cfg_g)
    tdl = Task("tdl", (1.0, 0.0), priority=5.0, execution_cost=4.0, deadline=6)
    g2.step(
        tick=0, robot_pos=(0.0, 0.0), robot_caps=frozenset(), speed=1.0, work_rate=1.0,
        battery=_bat(), known_tasks={"tdl": tdl}, active_task_id=None, completed_task_ids=set(), seq_allocator=_Seq(),
    )
    assigned, msgs = g2.step(
        tick=5, robot_pos=(0.0, 0.0), robot_caps=frozenset(), speed=1.0, work_rate=1.0,
        battery=_bat(), known_tasks={"tdl": tdl}, active_task_id=None, completed_task_ids=set(), seq_allocator=_Seq(),
    )
    assert assigned == []
    assert all(math.isfinite(float(m.payload["cost"])) for m in msgs)

    # A1-D10: AssignmentManager rejects stale epoch overwrites
    am = AssignmentManager("r0")
    am.set_owner("t0", "r1", 10, epoch=2, progress=3.0, state="IN_PROGRESS")
    rec = am.set_owner("t0", "r0", 11, epoch=1, progress=0.0, state="ASSIGNED")
    assert rec.owner_id == "r1"
    assert rec.epoch == 2
    assert rec.assigned_tick == 10
    assert rec.progress == 3.0
    assert rec.state == "IN_PROGRESS"


# ---------------------------------------------------------------------------
# Agent 2: Engine, Network, Partitions & GridMap
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_engine_battery_deaths_recovery_and_recovering_state() -> None:
    # A2-D1: battery depletion during motion emits BATTERY_DEPLETED + FailureIncident
    cfg_m = SimulationConfig(
        duration_ticks=5,
        robots=SimulationConfig().robots.model_copy(
            update={
                "fail_on_empty_battery": True,
                "idle_drain_per_tick": 0.0,
                "move_drain_per_unit": 1.0,
                "work_drain_per_unit": 0.0,
                "radio_drain_per_msg": 0.0,
                "explicit_robots": [
                    RobotSpec(robot_id="r0", position=(0.0, 0.0), speed=5.0, battery_capacity=10.0, initial_battery=2.0),
                    RobotSpec(robot_id="r1", position=(90.0, 90.0), speed=1.0, battery_capacity=100.0, initial_battery=100.0),
                ],
            }
        ),
        tasks=SimulationConfig().tasks.model_copy(
            update={"explicit_tasks": [TaskSpec(task_id="t0", position=(50.0, 0.0), execution_cost=5.0)]}
        ),
        fault_schedule=[
            FaultEventSpec(tick=2, event_type=FaultEventType.ROBOT_RECOVERY, robot_ids=["r0"]),
        ],
    )
    eng_m = SimulationEngine(cfg_m)
    eng_m.run()
    assert eng_m.robots["r0"].is_failed()
    assert eng_m.event_log.by_type(EventType.BATTERY_DEPLETED)
    assert len(eng_m.trace.failure_incidents) == 1  # A2-D3: no duplicate failure incident on rejected recovery!

    # A2-D12: work battery drain clamped to remaining task cost
    cfg_w = SimulationConfig(
        duration_ticks=2,
        robots=SimulationConfig().robots.model_copy(
            update={
                "idle_drain_per_tick": 0.0,
                "move_drain_per_unit": 0.0,
                "work_drain_per_unit": 1.0,
                "radio_drain_per_msg": 0.0,
                "explicit_robots": [
                    RobotSpec(robot_id="r0", position=(0.0, 0.0), work_rate=5.0, battery_capacity=10.0, initial_battery=10.0),
                ],
            }
        ),
        tasks=SimulationConfig().tasks.model_copy(
            update={"explicit_tasks": [TaskSpec(task_id="t0", position=(0.0, 0.0), execution_cost=0.5)]}
        ),
    )
    eng_w = SimulationEngine(cfg_w)
    eng_w.step()
    assert eng_w.robots["r0"].battery.level == pytest.approx(9.5)

    # A2-D3 + A2-D4: non-depleted ROBOT_RECOVERY resets FailureMonitor & exposes RECOVERING for 1 tick
    cfg_rec = SimulationConfig(
        duration_ticks=80,
        record_snapshots=True,
        snapshot_interval=1,
        robots=SimulationConfig().robots.model_copy(
            update={
                "explicit_robots": [
                    RobotSpec(robot_id="r0", position=(0.0, 0.0)),
                    RobotSpec(robot_id="r1", position=(5.0, 0.0)),
                    RobotSpec(robot_id="r2", position=(10.0, 0.0)),
                ]
            }
        ),
        tasks=SimulationConfig().tasks.model_copy(update={"explicit_tasks": []}),
        fault_schedule=[
            FaultEventSpec(tick=10, event_type=FaultEventType.ROBOT_FAILURE, robot_ids=["r0"]),
            FaultEventSpec(tick=75, event_type=FaultEventType.ROBOT_RECOVERY, robot_ids=["r0"]),
        ],
    )
    eng_rec = SimulationEngine(cfg_rec)
    eng_rec.run()
    snap_75 = next(s for s in eng_rec.trace.snapshots if s.tick == 75)
    r0_snap = next(r for r in snap_75.robots if r.robot_id == "r0")
    assert r0_snap.operational_state == OperationalState.RECOVERING.value
    assert eng_rec.trace.false_failure_declarations == 0


@pytest.mark.integration
def test_partition_subset_heal_gating_inject_stop_packet_loss_and_grid_map() -> None:
    # A2-D6: single-group subset sets partition_active=True when total_robots > group size
    pm = PartitionManager()
    pm.set_partition([["r0", "r1"]], total_robots=3)
    assert pm.partition_active is True
    assert pm.can_communicate("r0", "r2") is False

    # A2-D5: HEAL_PARTITION skips still-isolated robots in recovery_incidents
    cfg_p = build_scenario("baseline", seed=42, duration_ticks=80, num_robots=4, num_tasks=4)
    cfg_p.fault_schedule = [
        FaultEventSpec(tick=5, event_type=FaultEventType.ISOLATE_ROBOT, robot_ids=["r3"]),
        FaultEventSpec(tick=10, event_type=FaultEventType.CREATE_PARTITION, groups=[["r0", "r1"], ["r2"]]),
        FaultEventSpec(tick=70, event_type=FaultEventType.HEAL_PARTITION),
    ]
    eng_p = SimulationEngine(cfg_p)
    eng_p.run()
    assert all(inc.robot_id != "r3" for inc in eng_p.trace.recovery_incidents)
    assert all("r3" not in inc.affected_observers for inc in eng_p.trace.recovery_incidents)

    # A2-D10 + A2-D11: stop_on_complete emits SIM_END; SET_PACKET_LOSS logs event; INJECT_TASK clears MCT
    cfg_i = SimulationConfig(
        duration_ticks=50,
        robots=SimulationConfig().robots.model_copy(
            update={"explicit_robots": [RobotSpec(robot_id="r0", position=(0.0, 0.0), work_rate=10.0)]}
        ),
        tasks=SimulationConfig().tasks.model_copy(
            update={"explicit_tasks": [TaskSpec(task_id="t0", position=(0.0, 0.0), execution_cost=2.0)]}
        ),
        fault_schedule=[
            FaultEventSpec(tick=5, event_type=FaultEventType.SET_PACKET_LOSS, packet_loss=0.25),
            FaultEventSpec(
                tick=10,
                event_type=FaultEventType.INJECT_TASK,
                task=TaskSpec(task_id="t1", position=(0.0, 0.0), execution_cost=5.0),
            ),
        ],
    )
    eng_i = SimulationEngine(cfg_i)
    eng_i.run(stop_on_complete=False)
    assert eng_i.event_log.by_type(EventType.PACKET_LOSS_CHANGED)
    assert eng_i.event_log.by_type(EventType.TASK_STARTED)
    assert eng_i.trace.mission_completion_tick is not None and eng_i.trace.mission_completion_tick >= 10

    eng_stop = SimulationEngine(
        cfg_i.model_copy(update={"fault_schedule": []})
    )
    eng_stop.run(stop_on_complete=True)
    assert eng_stop.event_log.by_type(EventType.SIM_END)

    # A2-D9: drop_tail stops after first oversized message
    lim = BandwidthLimiter(enabled=True, max_messages_per_tick=10, max_bytes_per_tick=250, policy="drop_tail")
    m1 = Message("r0:1", "r0", "r1", MessageType.TASK_UPDATE, {}, send_time=0, seq_num=0, size_bytes=100)
    m2 = Message("r0:2", "r0", "r1", MessageType.TASK_UPDATE, {}, send_time=0, seq_num=1, size_bytes=200)
    m3 = Message("r0:3", "r0", "r1", MessageType.TASK_UPDATE, {}, send_time=0, seq_num=2, size_bytes=50)
    allowed, dropped = lim.filter_outbound("r0", [m1, m2, m3])
    assert [m.msg_id for m in allowed] == ["r0:1"]
    assert [m.msg_id for m in dropped] == ["r0:2", "r0:3"]

    # A2-D13: GridMap catches thin wall & blocks diagonal corner-cutting
    wall = RectObstacle("w", x_min=4.9, y_min=0.0, x_max=5.1, y_max=7.5)
    gm = GridMap(width=10.0, height=10.0, resolution=2.0, obstacles=[wall], clearance=0.0)
    path = gm.find_path((2.0, 2.0), (8.0, 2.0))
    prev = (2.0, 2.0)
    for wp in path:
        assert gm.has_line_of_sight(prev, wp)
        prev = wp
    # Diagonal corner check: A* must not cut diagonally across occupied orthogonal neighbors
    gm2 = GridMap(
        width=8.0,
        height=8.0,
        resolution=2.0,
        obstacles=[RectObstacle("pin", 3.9, 3.9, 4.1, 4.1)],
        clearance=0.0,
    )
    gm2.occupied[:] = False
    gm2.occupied[1, 2] = True
    gm2.occupied[2, 1] = True
    diag_path = gm2.find_path((3.0, 3.0), (5.0, 5.0))
    assert (5.0, 5.0) in diag_path and len(diag_path) > 1
    prev = (3.0, 3.0)
    for wp in diag_path:
        # Must route around via free cells, never jumping straight (1,1) -> (2,2)
        assert not (gm2._to_cell(prev) == (1, 1) and gm2._to_cell(wp) == (2, 2))
        prev = wp


# ---------------------------------------------------------------------------
# Agent 3: Metrics Integrity (O2, O3, M1-M17)
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_o3_network_conservation_identities_and_priority_ooo() -> None:
    for scen in ("baseline", "reconnection"):
        cfg = build_scenario(scen, seed=0, algorithm=CoordinationAlgorithm.CBBA, duration_ticks=120, num_robots=6, num_tasks=12)
        eng = SimulationEngine(cfg)
        eng.run()
        _assert_o3_identities(compute_run_metrics(eng))

    # Bandwidth + self-unicast + failed sender + TTL expiry
    net_cfg = CommunicationConfig(
        topology="full",
        loss_model="bernoulli",
        bernoulli_loss=0.2,
        bandwidth_enabled=True,
        max_messages_per_tick=2,
        max_bytes_per_tick=256,
        bandwidth_policy="priority",
        constant_delay=2,
        min_delay=2,
        default_msg_ttl=1,
    )
    net = CommunicationNetwork(net_cfg)
    net.update_topology({"r0": (0.0, 0.0), "r1": (1.0, 0.0), "r2": (2.0, 0.0)})
    m_self = Message("r0:self", "r0", "r0", MessageType.TASK_UPDATE, {}, send_time=0, seq_num=0, size_bytes=64)
    m_tu = Message("r0:tu", "r0", "r1", MessageType.TASK_UPDATE, {}, send_time=0, seq_num=1, size_bytes=64)
    m_hb = Message("r0:hb", "r0", "r1", MessageType.HEARTBEAT, {}, send_time=0, seq_num=2, size_bytes=64)
    m_big = Message("r0:big", "r0", None, MessageType.CBBA_CONSENSUS, {}, send_time=0, seq_num=3, size_bytes=300)
    # Failed sender emits nothing
    net.send_batch("r2", [m_tu], tick=0, all_robot_ids=["r0", "r1", "r2"], failed_ids=frozenset({"r2"}))
    assert net.stats.radio_tx_count == 0
    # Self-unicast filtered before BW; priority delivers hb (seq=2) and tu (seq=1) same tick -> OOO == 0
    net.send_batch("r0", [m_self, m_tu, m_hb, m_big], tick=0, all_robot_ids=["r0", "r1", "r2"], failed_ids=frozenset())
    assert net.stats.radio_tx_count == 3
    assert net.stats.radio_tx_bw_dropped == 1
    net.deliver_due(2)
    assert net.stats.out_of_order_deliveries == 0

    # Priority BW same-tick lossless check
    net2 = CommunicationNetwork(net_cfg.model_copy(update={"loss_model": "none", "default_msg_ttl": None}))
    net2.update_topology({"r0": (0.0, 0.0), "r1": (1.0, 0.0)})
    net2.send_batch("r0", [m_tu, m_hb], tick=0, all_robot_ids=["r0", "r1"], failed_ids=frozenset())
    assert net2.deliver_due(2) == 2
    assert net2.stats.out_of_order_deliveries == 0


@pytest.mark.integration
def test_o2_split_counters_and_m1_no_double_count() -> None:
    cfg = build_scenario("baseline", seed=0, algorithm=CoordinationAlgorithm.CBBA, duration_ticks=120, num_robots=6, num_tasks=12)
    eng = SimulationEngine(cfg)
    eng.run()
    m = compute_run_metrics(eng)
    # No tick-1 RECONCILE_SYNC storm
    assert all(ev.tick != 1 for ev in eng.event_log.by_type(EventType.RECONCILIATION_EVENT))
    split_sum = (
        m["stale_yield_reconcile_same_epoch"]
        + m["stale_yield_reconcile_higher_epoch"]
        + m["stale_yield_reconcile_release"]
        + m["stale_yield_task_update_release"]
        + m["stale_yield_lease_renew_higher_epoch"]
        + m["stale_yield_allocator_higher_epoch"]
    )
    assert m["stale_yield_events"] == split_sum

    # M1: yield_stale with winning_owner=None must increment stale_yields exactly once
    t0 = Task("t0", (10.0, 0.0), priority=3.0, execution_cost=5.0)
    t0.assign("r0", 0, epoch=0)
    r0 = RobotAgent(
        robot_id="r0", initial_position=(0.0, 0.0), speed=1.0, work_rate=1.0,
        task_reach_radius=2.0, capabilities=[], battery=_bat(), config=cfg,
        known_peer_ids=["r0", "r1"], initial_tasks={"t0": t0},
    )
    r0.state.active_task_id = "t0"
    emitted: list[tuple[str, str | None, dict[str, object]]] = []
    oc = ReconciliationOutcome(
        task_id="t0",
        winner="remote",
        action="yield_stale",
        winning_owner=None,
        winning_epoch=1,
        winning_progress=0.0,
        winning_state="UNASSIGNED",
    )
    r0.decision_engine._apply_reconciliation(r0.state, oc, "r1", 5, emitted)
    assert r0.state.stale_yields == 1
    assert sum(1 for e in emitted if e[0] == "STALE_ASSIGNMENT_YIELDED") == 1


@pytest.mark.unit
def test_m4_m5_m6_m10_m15_m16_and_stats_reports(tmp_path: Path) -> None:
    # M15: Jain all-zero -> None
    assert jains_fairness_index([0, 0, 0]) is None
    assert jains_fairness_index([]) is None

    # M5 & M10: all-expired tasks keep mission_completion_time=None and consistency=None
    cfg_exp = SimulationConfig(
        duration_ticks=30,
        robots=SimulationConfig().robots.model_copy(
            update={"explicit_robots": [RobotSpec(robot_id="r0", position=(0.0, 0.0)), RobotSpec(robot_id="r1", position=(10.0, 0.0))]}
        ),
        tasks=SimulationConfig().tasks.model_copy(
            update={"explicit_tasks": [TaskSpec(task_id="t0", position=(99.0, 99.0), execution_cost=50.0, deadline=1)]}
        ),
    )
    eng_exp = SimulationEngine(cfg_exp)
    eng_exp.run()
    m_exp = compute_run_metrics(eng_exp)
    assert m_exp["tasks_expired"] == 1 and m_exp["tasks_completed"] == 0
    assert m_exp["mission_completion_time"] is None
    assert m_exp["assignment_consistency_final"] is None
    assert m_exp["assignment_convergence_time"] is None

    # M16: set-difference undetected/unrecovered observer pairs
    eng_exp.trace.failure_incidents.append(
        FailureIncident(robot_id="r0", failure_tick=1, expected_observers={"r1", "r2"}, observer_confirmed_at={"r9": 5})
    )
    eng_exp.trace.recovery_incidents.append(
        RecoveryIncident(robot_id="r0", recovery_tick=2, affected_observers={"r1", "r2"}, observer_recovered_at={"r1": 6})
    )
    m_set = compute_run_metrics(eng_exp)
    assert m_set["undetected_failure_observer_pairs"] == 2
    assert m_set["unrecovered_observer_pairs"] == 1

    # M9 & M17: Holm-Bonferroni ignores NaN; finite effect sizes; length check
    hb = holm_bonferroni([0.04, math.nan, 0.01])
    assert hb[0] == pytest.approx(0.04)
    assert math.isnan(hb[1])
    assert hb[2] == pytest.approx(0.02)
    assert cohens_dz_paired([2.0, 2.0, 2.0], [1.0, 1.0, 1.0]) is None
    assert hedges_g([2.0, 2.0, 2.0], [1.0, 1.0, 1.0]) is None
    with pytest.raises(ValueError, match="equal length"):
        compare_paired([1.0, 2.0], [1.0])
    ind = compare_independent([1.0, 1.0, 1.0, 1.0], [2.0, 2.0, 2.0, 2.0])
    assert ind["shapiro_p_a"] is None and ind["effect_size"] is not None

    # M7 & M8 & RFC-8259 JSON
    df = pd.DataFrame(
        [
            {"scenario": "baseline", "algorithm": "cbba", "detector": "fixed", "reallocation_policy": "wait_until_confirmed", "bernoulli_loss": 0.0, "num_robots": 4, "num_tasks": 8, "seed": 0, "task_completion_rate": 1.0},
            {"scenario": "baseline", "algorithm": "greedy", "detector": "fixed", "reallocation_policy": "wait_until_confirmed", "bernoulli_loss": 0.0, "num_robots": 4, "num_tasks": 8, "seed": 0, "task_completion_rate": 0.9},
            {"scenario": "baseline", "algorithm": "cbba", "detector": "fixed", "reallocation_policy": "wait_until_confirmed", "bernoulli_loss": 0.0, "num_robots": 4, "num_tasks": 8, "seed": 1, "task_completion_rate": 1.0},
            {"scenario": "baseline", "algorithm": "greedy", "detector": "fixed", "reallocation_policy": "wait_until_confirmed", "bernoulli_loss": 0.0, "num_robots": 4, "num_tasks": 8, "seed": 1, "task_completion_rate": 0.8},
            {"scenario": "baseline", "algorithm": "cbba", "detector": "fixed", "reallocation_policy": "wait_until_confirmed", "bernoulli_loss": 0.0, "num_robots": 4, "num_tasks": 8, "seed": 2, "task_completion_rate": 0.95},
            {"scenario": "baseline", "algorithm": "greedy", "detector": "fixed", "reallocation_policy": "wait_until_confirmed", "bernoulli_loss": 0.0, "num_robots": 4, "num_tasks": 8, "seed": 2, "task_completion_rate": 0.75},
            {"scenario": "baseline", "algorithm": "cbba", "detector": "phi_accrual", "reallocation_policy": "wait_until_confirmed", "bernoulli_loss": 0.0, "num_robots": 4, "num_tasks": 8, "seed": 0, "task_completion_rate": 0.5},
        ]
    )
    deg = attach_baseline_degradation(df)
    assert deg["mission_degradation"].notna().all()
    csv_path = tmp_path / "results.csv"
    df.to_csv(csv_path, index=False)
    _md, js = generate_report(csv_path, tmp_path / "out")
    parsed = json.loads(js.read_text(encoding="utf-8"), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    assert len(parsed["pairwise_comparisons"]) == 1  # stratified by detector!
    assert parsed["pairwise_comparisons"][0]["strata"]["detector"] == "fixed"


# ---------------------------------------------------------------------------
# Agent 4: Determinism, Recording Neutrality, Replay & BatchRunner
# ---------------------------------------------------------------------------


def _run_digest_code() -> str:
    return (
        "import hashlib, json\n"
        "from resilient.core.configuration import CoordinationAlgorithm\n"
        "from resilient.core.simulation import SimulationEngine\n"
        "from resilient.evaluation.metrics import compute_run_metrics\n"
        "from resilient.experiments.scenarios import build_scenario\n"
        "cfg = build_scenario('reconnection', seed=42, algorithm=CoordinationAlgorithm.CBBA, duration_ticks=80, num_robots=6, num_tasks=12)\n"
        "eng = SimulationEngine(cfg)\n"
        "eng.run()\n"
        "m = compute_run_metrics(eng)\n"
        "payload = {'metrics': m, 'events': [e.to_dict() for e in eng.event_log.events]}\n"
        "print(hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest())\n"
    )


@pytest.mark.integration
def test_cross_process_pythonhashseed_and_recording_neutrality() -> None:
    digests = []
    for hseed in ("1", "9999"):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = hseed
        res = subprocess.run(
            [sys.executable, "-c", _run_digest_code()],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        digests.append(res.stdout.strip())
    assert digests[0] == digests[1]

    # Recording neutrality across flag combinations + final snapshot present
    base_metrics = None
    base_events = None
    for rec_ev, rec_sn, interval in ((False, False, 1), (False, True, 3), (True, False, 1), (True, True, 3)):
        cfg = build_scenario("reconnection", seed=42, duration_ticks=61, num_robots=5, num_tasks=10)
        cfg.record_events = rec_ev
        cfg.record_snapshots = rec_sn
        cfg.snapshot_interval = interval
        eng = SimulationEngine(cfg)
        eng.run()
        m = compute_run_metrics(eng)
        m.pop("config_hash")
        if base_metrics is None:
            base_metrics = m
        else:
            assert m == base_metrics
        if rec_ev:
            evs = [e.to_dict() for e in eng.event_log.events]
            for ev in evs:
                if ev["event_type"] == "SIM_START":
                    ev["data"].pop("config_hash", None)
            if base_events is None:
                base_events = evs
            else:
                assert evs == base_events
        if rec_sn:
            assert eng.trace.snapshots[-1].tick == 60


@pytest.mark.unit
def test_batch_resume_sim_config_hash_and_replay_fidelity(tmp_path: Path) -> None:
    c1 = build_scenario("baseline", seed=0, duration_ticks=30, num_robots=4, num_tasks=8)
    c2 = c1.model_copy(update={"record_events": False, "record_snapshots": True, "snapshot_interval": 5})
    assert c1.config_hash() != c2.config_hash()
    assert c1.sim_config_hash() == c2.sim_config_hash()

    out = tmp_path / "batch"
    runner = BatchRunner()
    csv_path = runner.run_batch([c1], out, resume=False)
    m1 = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    runner.run_batch([c2], out, resume=True)
    m2 = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    df = pd.read_csv(csv_path)
    assert len(df) == 1
    assert m2["started_at"] == m1["started_at"]
    assert len(m2["resume_history"]) == 1

    # Replay fidelity: event sums, events_up_to, consistency no jump, dropped_frame_count, schema & hash check
    cfg = build_scenario(
        "reconnection",
        seed=7,
        detector=FailureDetectorType.PHI_ACCRUAL,
        duration_ticks=60,
        num_robots=5,
        num_tasks=10,
    )
    sess = SimulationSessionManager(config=cfg, snapshot_interval=3, max_snapshots=50)
    sess.run_to_completion()
    assert sum(f.new_event_count for f in sess.replay.frames) == len(sess.replay.events)
    assert sess.replay.schema_version == 1
    assert sess.replay.metadata.get("sim_config_hash") == cfg.sim_config_hash()
    # events_up_to(tick) excludes step-tick events not yet applied
    ev_t10 = sess.replay.events_up_to(10)
    assert all(int(e["tick"]) < 10 for e in ev_t10)
    assert any(r.phi_value for r in sess.replay.frames[-1].robots)

    rpath = tmp_path / "ok.replay.json.gz"
    sess.save_replay(rpath)
    reloaded = ReplayRecording.load_gzip(rpath)
    assert reloaded.schema_version == 1
    assert len(reloaded.frames) == len(sess.replay.frames)

    # Tampered hash rejected
    import gzip

    with gzip.open(rpath, "rt", encoding="utf-8") as gz_in:
        raw = json.load(gz_in)
    raw["seed"] = 999999
    raw["config_dict"]["seed"] = 999999
    bad_path = tmp_path / "bad.replay.json.gz"
    with gzip.open(bad_path, "wt", encoding="utf-8") as gz:
        json.dump(raw, gz)
    with pytest.raises(ValueError, match="config_hash mismatch"):
        ReplayRecording.load_gzip(bad_path)

    # Truncation counts dropped frames; load_replay syncs metadata & failed load keeps state intact
    sess_cap = SimulationSessionManager(config=cfg, snapshot_interval=2, max_snapshots=10)
    sess_cap.run_to_completion()
    assert sess_cap.replay.truncated is True
    assert sess_cap.replay.dropped_frame_count > 0
    assert sess_cap.replay.frames[-1].tick == 60

    loader = SimulationSessionManager(config=cfg, snapshot_interval=7, max_snapshots=55)
    loader.load_replay(rpath)
    assert loader.snapshot_interval == 3
    assert loader.max_snapshots == 50
    prev_frames = len(loader.replay.frames)
    loader.load_replay(bad_path)
    assert loader.last_error is not None
    assert loader.status == SimulationStatus.COMPLETED
    assert len(loader.replay.frames) == prev_frames


# ---------------------------------------------------------------------------
# Agent 5: Cross-Component Tombstones, Expired Reconcile & V4 Races
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_cbba_tombstone_gossip_syncs_local_tasks_and_expired_reconcile() -> None:
    cfg = SimulationConfig(
        coordination=CoordinationConfig(algorithm=CoordinationAlgorithm.CBBA, cbba_lock_in_progress=True)
    )
    t0 = Task("t0", (10.0, 0.0), priority=3.0, execution_cost=5.0)
    t1 = Task("t1", (20.0, 0.0), priority=3.0, execution_cost=5.0)
    t1.expire()
    r0 = RobotAgent(
        robot_id="r0", initial_position=(0.0, 0.0), speed=1.0, work_rate=1.0,
        task_reach_radius=2.0, capabilities=[], battery=_bat(), config=cfg,
        known_peer_ids=["r0", "r1"], initial_tasks={"t0": t0, "t1": t1},
    )
    tomb = Message(
        "r1:cbba:0", "r1", "r0", MessageType.CBBA_CONSENSUS,
        {
            "winning_bids": {"t0": 0.0, "t1": 0.0},
            "winning_agents": {"t0": "r1", "t1": "r1"},
            "timestamps": {"r1": 5},
            "task_epochs": {"t0": 0, "t1": 0},
            "completed_tasks": {"t0": ["r1", 5], "t1": ["r1", 5]},
        },
        send_time=5,
        seq_num=0,
    )
    r0.step(LocalObservation(tick=6, inbox_messages=(tomb,)))
    assert r0.state.local_tasks["t0"].state == TaskState.COMPLETED
    assert r0.state.local_tasks["t0"].completed_by == "r1"
    # EXPIRED task stays EXPIRED (does not flip to COMPLETED)
    assert r0.state.local_tasks["t1"].state == TaskState.EXPIRED

    # RECONCILE_SYNC(EXPIRED) clears active_task_id, lock, lease & AssignmentManager
    t2 = Task("t2", (5.0, 0.0), priority=4.0, execution_cost=5.0)
    t2.assign("r0", 0, epoch=0)
    t2.start("r0", 0)
    r0.state.local_tasks["t2"] = t2
    r0.state.active_task_id = "t2"
    r0.leases.grant_or_renew("t2", "r0", 0, 0)
    r0.allocator.force_yield_task("t2", "r0", 0, 0)
    r0.allocator.set_active_lock("t2")
    oc = ReconciliationOutcome(
        task_id="t2",
        winner="remote",
        action="adopt_remote",
        winning_owner=None,
        winning_epoch=1,
        winning_progress=0.0,
        winning_state=TaskState.EXPIRED.value,
    )
    emitted: list[tuple[str, str | None, dict[str, object]]] = []
    r0.decision_engine._apply_reconciliation(r0.state, oc, "r1", 7, emitted)
    assert r0.state.local_tasks["t2"].state == TaskState.EXPIRED
    assert r0.state.active_task_id is None
    assert "t2" not in r0.leases.leases
    assert r0.assignments.records["t2"].state == TaskState.EXPIRED.value


@pytest.mark.integration
def test_v4_handoff_battery_check_and_cbba_before_ack_and_lease_drift() -> None:
    cfg = SimulationConfig(
        coordination=CoordinationConfig(
            algorithm=CoordinationAlgorithm.CBBA,
            cost=CostFunctionConfig(enforce_battery_constraint=True, battery_reserve_fraction=0.2),
        )
    )
    t0 = Task("t0", (50.0, 0.0), priority=3.0, execution_cost=50.0)
    r1 = RobotAgent(
        robot_id="r1", initial_position=(0.0, 0.0), speed=1.0, work_rate=1.0,
        task_reach_radius=2.0, capabilities=[], battery=_bat(level=42.0),  # 21% > 20% low thresh, yet 42-5=37 < 40 reserve!
        config=cfg, known_peer_ids=["r0", "r1"], initial_tasks={"t0": t0},
    )
    req = Message(
        "r0:ho:0", "r0", "r1", MessageType.HANDOFF_REQUEST,
        {"task_id": "t0", "epoch": 0, "progress": 0.0}, send_time=1, seq_num=0,
    )
    ack = r1.decision_engine._handle_handoff_request(r1.state, r1.battery, req, 1)
    assert ack is not None and ack.payload["accepted"] is False

    # cbba_before_handoff_ack race: consensus announcing target at epoch+1 completes pending handoff
    r0 = RobotAgent(
        robot_id="r0", initial_position=(0.0, 0.0), speed=1.0, work_rate=1.0,
        task_reach_radius=2.0, capabilities=[], battery=_bat(), config=cfg,
        known_peer_ids=["r0", "r1"], initial_tasks={"t0": t0.clone()},
    )
    r0.state.local_tasks["t0"].assign("r0", 0, epoch=0)
    r0.state.active_task_id = "t0"
    r0.handoff.create_request(sender_id="r0", target_id="r1", task_id="t0", epoch=0, progress=0.0, tick=1, seq_num=0)
    r0.allocator.force_yield_task("t0", "r1", 1, 2)
    emitted: list[tuple[str, str | None, dict[str, object]]] = []
    r0.decision_engine._sync_local_tasks_from_allocator(r0.state, 2, emitted=emitted)
    assert "t0" not in r0.handoff.pending
    assert r0.state.active_task_id is None
    assert r0.state.handoffs_sent == 1
    assert any(e[0] == "HANDOFF_COMPLETED" for e in emitted)

    # Same-epoch owner None removes stale lease (prevents lease drift)
    r0.leases.grant_or_renew("t0", "r0", 1, 2)
    r0.allocator.force_yield_task("t0", None, 1, 3)
    r0.decision_engine._sync_local_tasks_from_allocator(r0.state, 3)
    assert "t0" not in r0.leases.leases
