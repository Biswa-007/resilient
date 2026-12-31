"""Top-level discrete-time simulation engine orchestrating RESILIENT runs."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from resilient.agents.battery import BatteryModel
from resilient.agents.perception import LocalObservation
from resilient.agents.robot import RobotAgent
from resilient.communication.network import CommunicationNetwork
from resilient.core.configuration import (
    FaultEventSpec,
    FaultEventType,
    SimulationConfig,
    WorldConfig,
)
from resilient.core.events import EventLog, EventType
from resilient.core.scheduler import DiscreteScheduler
from resilient.core.state import (
    FailureIncident,
    NetworkSnapshot,
    RecoveryIncident,
    RobotSnapshot,
    SimulationSnapshot,
    SimulationTrace,
    TaskSnapshot,
)
from resilient.environment.map import euclidean_distance
from resilient.environment.obstacles import CircleObstacle, Obstacle, RectObstacle
from resilient.environment.world import World
from resilient.environment.zones import Zone, ZoneType
from resilient.fault_detection.suspicion_state import SuspicionState
from resilient.tasks.task import Task
from resilient.tasks.task_generator import generate_tasks
from resilient.tasks.task_manager import TaskManager
from resilient.tasks.task_state import TaskState


def _build_world(cfg: WorldConfig) -> World:
    obstacles: list[Obstacle] = []
    for obs in cfg.obstacles:
        if obs.kind == "circle":
            assert obs.cx is not None and obs.cy is not None and obs.radius is not None
            obstacles.append(
                CircleObstacle(obs.obstacle_id, obs.cx, obs.cy, obs.radius)
            )
        else:
            assert (
                obs.x_min is not None
                and obs.y_min is not None
                and obs.x_max is not None
                and obs.y_max is not None
            )
            obstacles.append(
                RectObstacle(obs.obstacle_id, obs.x_min, obs.y_min, obs.x_max, obs.y_max)
            )
    zones = [
        Zone(
            zone_id=z.zone_id,
            zone_type=ZoneType(z.zone_type),
            x_min=z.x_min,
            y_min=z.y_min,
            x_max=z.x_max,
            y_max=z.y_max,
            attenuation=z.attenuation,
        )
        for z in cfg.zones
    ]
    return World(
        width=cfg.width,
        height=cfg.height,
        obstacles=obstacles,
        zones=zones,
        grid_resolution=cfg.grid_resolution,
    )


def _spawn_robots(
    cfg: SimulationConfig,
    world: World,
    initial_catalog: dict[str, Task],
    rng: np.random.Generator,
) -> list[RobotAgent]:
    rc = cfg.robots
    if rc.explicit_robots is not None:
        robot_ids = [r.robot_id for r in rc.explicit_robots]
        agents: list[RobotAgent] = []
        for spec in rc.explicit_robots:
            bat = BatteryModel(
                capacity=spec.battery_capacity,
                level=spec.initial_battery,
                idle_drain_per_tick=rc.idle_drain_per_tick,
                move_drain_per_unit=rc.move_drain_per_unit,
                work_drain_per_unit=rc.work_drain_per_unit,
                radio_drain_per_msg=rc.radio_drain_per_msg,
                low_threshold_fraction=rc.low_battery_fraction,
                fail_on_empty=rc.fail_on_empty_battery,
            )
            agents.append(
                RobotAgent(
                    robot_id=spec.robot_id,
                    initial_position=world.clamp(*spec.position),
                    speed=spec.speed,
                    work_rate=spec.work_rate,
                    task_reach_radius=rc.task_reach_radius,
                    capabilities=spec.capabilities,
                    battery=bat,
                    config=cfg,
                    known_peer_ids=robot_ids,
                    initial_tasks=initial_catalog if cfg.tasks.initial_knowledge == "full" else {},
                )
            )
        return agents

    n = rc.count
    robot_ids = [f"r{i}" for i in range(n)]
    positions: list[tuple[float, float]] = []
    if rc.placement == "grid":
        cols = max(1, math.ceil(math.sqrt(n)))
        rows = max(1, math.ceil(n / cols))
        for i in range(n):
            r, c = divmod(i, cols)
            x = (c + 0.5) * (world.width / cols)
            y = (r + 0.5) * (world.height / rows)
            positions.append(world.clamp(x, y))
    elif rc.placement == "base":
        for _ in range(n):
            x = float(rng.uniform(3.0, min(18.0, world.width * 0.25)))
            y = float(rng.uniform(3.0, min(18.0, world.height * 0.25)))
            positions.append(world.clamp(x, y))
    elif rc.placement == "perimeter":
        cx, cy = world.width * 0.5, world.height * 0.5
        rad = min(world.width, world.height) * 0.42
        for i in range(n):
            ang = 2.0 * math.pi * i / max(1, n)
            positions.append(world.clamp(cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    else:
        for _ in range(n):
            for _attempt in range(50):
                px = float(rng.uniform(2.0, max(2.1, world.width - 2.0)))
                py = float(rng.uniform(2.0, max(2.1, world.height - 2.0)))
                if not world.is_blocked(px, py, margin=0.5):
                    positions.append((px, py))
                    break
            else:
                positions.append(world.clamp(world.width * 0.5, world.height * 0.5))

    pool = list(rc.capability_pool)
    agents = []
    for i, rid in enumerate(robot_ids):
        if pool:
            min_c = min(rc.min_capabilities_per_robot, len(pool))
            # Guarantee every capability is covered across the team by round-robin assignment first
            chosen = {pool[i % len(pool)]}
            if len(chosen) < min_c:
                extras = [p for p in pool if p not in chosen]
                pick = rng.choice(extras, size=min(min_c - len(chosen), len(extras)), replace=False)
                chosen.update(str(p) for p in pick)
            # Optionally grant one extra capability with 40% probability
            remaining = [p for p in pool if p not in chosen]
            if remaining and float(rng.random()) < 0.4:
                chosen.add(remaining[int(rng.integers(0, len(remaining)))])
            caps = sorted(chosen)
        else:
            caps = []

        bat = BatteryModel(
            capacity=rc.battery_capacity,
            level=rc.battery_capacity,
            idle_drain_per_tick=rc.idle_drain_per_tick,
            move_drain_per_unit=rc.move_drain_per_unit,
            work_drain_per_unit=rc.work_drain_per_unit,
            radio_drain_per_msg=rc.radio_drain_per_msg,
            low_threshold_fraction=rc.low_battery_fraction,
            fail_on_empty=rc.fail_on_empty_battery,
        )
        agents.append(
            RobotAgent(
                robot_id=rid,
                initial_position=positions[i],
                speed=rc.default_speed,
                work_rate=rc.default_work_rate,
                task_reach_radius=rc.task_reach_radius,
                capabilities=caps,
                battery=bat,
                config=cfg,
                known_peer_ids=robot_ids,
                initial_tasks=initial_catalog if cfg.tasks.initial_knowledge == "full" else {},
            )
        )
    return agents


class SimulationEngine:
    """Discrete-time simulation engine maintaining strict agent locality."""

    def __init__(self, config: SimulationConfig) -> None:
        self.config = config.model_copy(deep=True)
        self.current_tick: int = 0
        self.finished: bool = False
        self.world: World
        self.task_manager: TaskManager
        self.network: CommunicationNetwork
        self.robots: dict[str, RobotAgent]
        self.robot_ids: list[str]
        self.scheduler: DiscreteScheduler
        self.event_log: EventLog
        self.trace: SimulationTrace
        self._discovered_by_robot: dict[str, set[str]]
        self._prev_dup_pairs: set[tuple[str, str]]
        self._prev_dup_tids: set[str]
        self._seen_lease_expirations: set[tuple[str, int]]
        self._stable_streak: int
        self._post_heal_streak: int
        self._prev_failed_set: set[str]
        self._prev_assigned_owners: dict[str, str | None]
        self._open_failure_incident: dict[str, FailureIncident]
        self._open_recovery_incident: dict[str, RecoveryIncident]
        self.reset()

    def reset(self) -> None:
        """Reset engine deterministically to tick 0 using ``config.seed``."""
        root_seq = np.random.SeedSequence(self.config.seed)
        child_seqs = root_seq.spawn(4)
        task_rng = np.random.default_rng(child_seqs[0])
        robot_rng = np.random.default_rng(child_seqs[1])
        loss_rng = np.random.default_rng(child_seqs[2])
        latency_rng = np.random.default_rng(child_seqs[3])

        self.current_tick = 0
        self.finished = False
        self.world = _build_world(self.config.world)
        tasks = generate_tasks(
            self.config.tasks,
            self.world,
            task_rng,
            capability_pool=self.config.robots.capability_pool,
        )
        self.task_manager = TaskManager(
            tasks,
            duplicate_completion_policy=self.config.recovery.duplicate_completion_policy,
        )
        catalog = self.task_manager.snapshot_catalog()
        robot_list = _spawn_robots(self.config, self.world, catalog, robot_rng)
        self.robots = {r.robot_id: r for r in robot_list}
        self.robot_ids = sorted(self.robots.keys())
        self.network = CommunicationNetwork(
            self.config.communication,
            loss_rng=loss_rng,
            latency_rng=latency_rng,
        )
        self.scheduler = DiscreteScheduler(self.config.fault_schedule)
        self.event_log = EventLog(enabled=self.config.record_events)
        self.trace = SimulationTrace()
        self._discovered_by_robot = {
            rid: set(catalog.keys()) if self.config.tasks.initial_knowledge == "full" else set()
            for rid in self.robot_ids
        }
        self._prev_dup_pairs = set()
        self._prev_dup_tids = set()
        self._seen_lease_expirations = set()
        self._stable_streak = 0
        self._post_heal_streak = 0
        self._prev_failed_set = set()
        self._prev_assigned_owners = {t.task_id: None for t in tasks}
        self._open_failure_incident = {}
        self._open_recovery_incident = {}
        self.event_log.record(
            0,
            EventType.SIM_START,
            data={
                "scenario": self.config.scenario_name,
                "seed": self.config.seed,
                "config_hash": self.config.config_hash(),
                "num_robots": len(self.robot_ids),
                "num_tasks": len(self.task_manager),
                "algorithm": self.config.coordination.algorithm.value,
                "detector": self.config.failure_detection.detector.value,
            },
        )
        self._update_network_topology()

    def _failed_ids(self) -> frozenset[str]:
        return frozenset(rid for rid, r in self.robots.items() if r.is_failed())

    def _positions(self) -> dict[str, tuple[float, float]]:
        return {rid: r.position for rid, r in self.robots.items()}

    def _update_network_topology(self) -> None:
        self.network.update_topology(
            self._positions(),
            world=self.world,
            failed_ids=self._failed_ids(),
        )

    def _apply_scheduled_event(self, ev: FaultEventSpec, tick: int) -> None:
        if ev.event_type == FaultEventType.ROBOT_FAILURE:
            for rid in ev.robot_ids:
                if rid in self.robots and not self.robots[rid].is_failed():
                    self.robots[rid].apply_physical_failure()
                    self.network.queue.drop_inboxes_for(rid)
                    self.event_log.record(tick, EventType.ROBOT_FAILED, rid, {"note": ev.note})
                    expected = {p for p in self.robot_ids if p != rid and not self.robots[p].is_failed()}
                    inc = FailureIncident(robot_id=rid, failure_tick=tick, expected_observers=expected)
                    self.trace.failure_incidents.append(inc)
                    self._open_failure_incident[rid] = inc

        elif ev.event_type == FaultEventType.ROBOT_RECOVERY:
            for rid in ev.robot_ids:
                if rid in self.robots and self.robots[rid].is_failed():
                    robot = self.robots[rid]
                    if robot.battery.fail_on_empty and robot.battery.is_depleted:
                        self.event_log.record(
                            tick,
                            EventType.BATTERY_DEPLETED,
                            rid,
                            {"battery": 0.0, "recovery_rejected": True, "note": ev.note},
                        )
                        continue
                    robot.apply_physical_recovery(tick)
                    self.event_log.record(tick, EventType.ROBOT_RECOVERED, rid, {"note": ev.note})
                    self._open_failure_incident.pop(rid, None)
                    self._start_recovery_incident(rid, tick)

        elif ev.event_type == FaultEventType.ISOLATE_ROBOT:
            for rid in ev.robot_ids:
                if rid in self.robots:
                    self.network.partitions.isolate(rid)
                    self.event_log.record(tick, EventType.ROBOT_ISOLATED, rid, {"note": ev.note})

        elif ev.event_type == FaultEventType.RECONNECT_ROBOT:
            for rid in ev.robot_ids:
                if rid in self.robots:
                    self.network.partitions.reconnect(rid)
                    self.event_log.record(tick, EventType.ROBOT_RECONNECTED, rid, {"note": ev.note})
                    self._start_recovery_incident(rid, tick)
                    self._mark_heal_checkpoint(tick)

        elif ev.event_type == FaultEventType.CREATE_PARTITION:
            if ev.groups:
                self.network.partitions.set_partition(ev.groups, total_robots=len(self.robot_ids))
                self.event_log.record(
                    tick, EventType.PARTITION_CREATED, data={"groups": ev.groups, "note": ev.note}
                )

        elif ev.event_type == FaultEventType.HEAL_PARTITION:
            prev_groups = self.network.partitions.groups()
            self.network.partitions.heal_partition()
            self.event_log.record(
                tick, EventType.PARTITION_HEALED, data={"prev_groups": prev_groups, "note": ev.note}
            )
            self._mark_heal_checkpoint(tick)
            for rid in self.robot_ids:
                if not self.robots[rid].is_failed() and not self.network.partitions.is_isolated(rid):
                    self._start_recovery_incident(rid, tick)

        elif ev.event_type == FaultEventType.SET_PACKET_LOSS:
            if ev.packet_loss is not None:
                self.network.set_packet_loss(ev.packet_loss)
                self.event_log.record(
                    tick,
                    EventType.PACKET_LOSS_CHANGED,
                    data={"packet_loss": float(ev.packet_loss), "note": ev.note},
                )

        elif ev.event_type == FaultEventType.INJECT_TASK and ev.task is not None:
            spec = ev.task
            t = Task(
                task_id=spec.task_id,
                position=self.world.clamp(*spec.position),
                priority=spec.priority,
                execution_cost=spec.execution_cost,
                required_capabilities=frozenset(spec.required_capabilities),
                estimated_duration=spec.estimated_duration,
                deadline=spec.deadline,
                zone_id=spec.zone_id,
                release_time=max(tick, spec.release_time),
            )
            self.task_manager.add_task(t)
            if not t.is_terminal:
                self.trace.mission_completion_tick = None
            self.event_log.record(tick, EventType.TASK_INJECTED, t.task_id, {"position": list(t.position)})
            # Make immediately discoverable in full-knowledge mode
            if self.config.tasks.initial_knowledge == "full":
                for rid in self.robot_ids:
                    self._discovered_by_robot[rid].discard(t.task_id)

    def _start_recovery_incident(self, robot_id: str, tick: int) -> None:
        affected: set[str] = set()
        for obs_id in self.robot_ids:
            if obs_id == robot_id or self.robots[obs_id].is_failed():
                continue
            if not self.network.partitions.can_communicate(obs_id, robot_id):
                continue
            st = self.robots[obs_id].failure_monitor.get_state(robot_id)
            if st in {SuspicionState.UNREACHABLE, SuspicionState.CONFIRMED_FAILED}:
                affected.add(obs_id)
        if affected:
            inc = RecoveryIncident(robot_id=robot_id, recovery_tick=tick, affected_observers=affected)
            self.trace.recovery_incidents.append(inc)
            self._open_recovery_incident[robot_id] = inc

    def _mark_heal_checkpoint(self, tick: int) -> None:
        self.trace.last_perturbation_heal_tick = tick
        self.trace.post_heal_convergence_tick = None
        self.trace.repaired_after_heal_completed = 0
        self._post_heal_streak = 0
        self.trace.pending_tasks_at_last_heal = {
            t.task_id for t in self.task_manager.active_tasks()
        }

    def _newly_discovered_tasks_for(self, robot: RobotAgent) -> tuple[Task, ...]:
        seen = self._discovered_by_robot[robot.robot_id]
        found: list[Task] = []
        sense_radius = max(self.config.communication.comm_range, 30.0)
        for task in self.task_manager.all_tasks():
            if task.task_id in seen or task.release_time > self.current_tick:
                continue
            if self.config.tasks.initial_knowledge == "full" or euclidean_distance(robot.position, task.position) <= sense_radius:
                seen.add(task.task_id)
                found.append(task.clone())
        return tuple(found)

    def step(self) -> bool:
        """Advance the simulation by one discrete tick. Returns False when finished."""
        if self.finished:
            return False

        tick = self.current_tick

        # 1. Apply scheduled fault / network / task injection events
        for ev in self.scheduler.events_at(tick):
            self._apply_scheduled_event(ev, tick)

        # 2. Expire overdue ground-truth tasks
        expired_ids = self.task_manager.expire_overdue(tick)
        for tid in expired_ids:
            self.event_log.record(tick, EventType.TASK_EXPIRED, tid)

        # 3. Rebuild connectivity graph & deliver due messages
        failed_now = self._failed_ids()
        self._update_network_topology()
        self.network.deliver_due(tick, failed_ids=failed_now)

        # 4. Run each alive robot's strictly local decision engine
        pending_outbound: list[tuple[str, list[Any]]] = []
        for rid in self.robot_ids:
            robot = self.robots[rid]
            if robot.is_failed():
                continue
            inbox = tuple(self.network.drain_inbox(rid))
            discovered = self._newly_discovered_tasks_for(robot)
            obs = LocalObservation(
                tick=tick,
                inbox_messages=inbox,
                discovered_tasks=discovered,
                expired_task_ids=tuple(expired_ids),
                dt=self.config.dt,
            )
            action = robot.step(obs)

            # Check if battery depletion triggered failure during step
            if robot.is_failed() and rid not in failed_now:
                expected = {p for p in self.robot_ids if p != rid and not self.robots[p].is_failed()}
                inc = FailureIncident(robot_id=rid, failure_tick=tick, expected_observers=expected)
                self.trace.failure_incidents.append(inc)
                self._open_failure_incident[rid] = inc

            # Record agent-emitted events into simulator event log
            for ev_type_str, entity_id, data in action.emitted_events:
                ev_type = EventType(ev_type_str)
                self.event_log.record(tick, ev_type, entity_id, dict(data))
                if ev_type == EventType.STALE_ASSIGNMENT_YIELDED:
                    self.trace.stale_yield_events += 1
                    cause = data.get("cause")
                    if cause == "reconcile_same_epoch":
                        self.trace.stale_yield_reconcile_same_epoch += 1
                        if data.get("was_active"):
                            self.trace.stale_yield_reconcile_same_epoch_active += 1
                    elif cause == "reconcile_higher_epoch":
                        self.trace.stale_yield_reconcile_higher_epoch += 1
                    elif cause == "reconcile_release":
                        self.trace.stale_yield_reconcile_release += 1
                    elif cause == "task_update_release":
                        self.trace.stale_yield_task_update_release += 1
                    elif cause == "lease_renew_higher_epoch":
                        self.trace.stale_yield_lease_renew_higher_epoch += 1
                    elif cause == "allocator_higher_epoch":
                        self.trace.stale_yield_allocator_higher_epoch += 1
                elif ev_type == EventType.HANDOFF_COMPLETED:
                    self.trace.handoff_completed_events += 1
                elif ev_type == EventType.LEASE_EXPIRED:
                    self.trace.lease_expired_events += 1
                    if entity_id is not None:
                        raw_ep = data.get("old_epoch")
                        key_ep = raw_ep if isinstance(raw_ep, int) else -1
                        exp_key = (entity_id, key_ep)
                        if exp_key not in self._seen_lease_expirations:
                            self._seen_lease_expirations.add(exp_key)
                            self.trace.unique_lease_expirations += 1
                elif ev_type == EventType.RECONCILIATION_EVENT:
                    if data.get("action") in {"adopt_remote", "yield_stale"}:
                        self.trace.reconciliation_active_updates += 1
                    else:
                        self.trace.reconciliation_events += 1
                elif ev_type == EventType.TASK_RELEASED:
                    self.trace.task_release_events += 1
                elif ev_type == EventType.SUSPICION_CHANGED and entity_id is not None:
                    self._handle_suspicion_trace_event(tick, data.get("observer"), entity_id, data.get("new"))

            # Apply physical movement bounded by world obstacles
            if action.desired_goal is not None and action.max_move_distance > 0.0:
                new_pos = self.world.grid_map.step_toward(
                    robot.position, action.desired_goal, action.max_move_distance
                )
                dist_moved = euclidean_distance(robot.position, new_pos)
                died_moving = robot.commit_motion(new_pos, dist_moved)
                if died_moving:
                    self.event_log.record(tick, EventType.BATTERY_DEPLETED, rid, {"battery": 0.0})
                    expected = {p for p in self.robot_ids if p != rid and not self.robots[p].is_failed()}
                    inc = FailureIncident(robot_id=rid, failure_tick=tick, expected_observers=expected)
                    self.trace.failure_incidents.append(inc)
                    self._open_failure_incident[rid] = inc

            if action.work_units > 0.0:
                self.trace.total_work_units += action.work_units

            # Audit physical completion claims in ground-truth TaskManager
            if action.completed_task_id is not None:
                gt_comp = self.task_manager.get(action.completed_task_id)
                if not gt_comp.is_terminal and gt_comp.started_at is None:
                    self.event_log.record(
                        tick, EventType.TASK_STARTED, action.completed_task_id, {"robot_id": rid}
                    )
                is_first, conflict = self.task_manager.record_completion_claim(
                    action.completed_task_id, rid, tick
                )
                if is_first:
                    self.event_log.record(
                        tick, EventType.TASK_COMPLETED, action.completed_task_id, {"robot_id": rid}
                    )
                    if action.completed_task_id in self.trace.pending_tasks_at_last_heal:
                        self.trace.repaired_after_heal_completed += 1
                elif conflict is not None:
                    self.event_log.record(
                        tick,
                        EventType.DUPLICATE_COMPLETION,
                        conflict.task_id,
                        {
                            "canonical_robot": conflict.canonical_robot_id,
                            "canonical_tick": conflict.canonical_tick,
                            "conflicting_robot": conflict.conflicting_robot_id,
                            "conflicting_tick": conflict.conflicting_tick,
                        },
                    )
            elif action.work_task_id is not None and action.work_units > 0.0:
                gt_task = self.task_manager.get(action.work_task_id)
                if not gt_task.is_terminal:
                    if gt_task.owner_id is None:
                        gt_task.assign(rid, tick)
                    if gt_task.owner_id == rid:
                        if gt_task.state == TaskState.ASSIGNED:
                            gt_task.start(rid, tick)
                            self.event_log.record(tick, EventType.TASK_STARTED, gt_task.task_id, {"robot_id": rid})
                        gt_task.progress = min(gt_task.execution_cost, gt_task.progress + action.work_units)

            if action.outgoing_messages:
                pending_outbound.append((rid, list(action.outgoing_messages)))

        # 5. Transmit all outbound messages through CommunicationNetwork
        failed_after = self._failed_ids()
        self._update_network_topology()
        for sender_id, msgs in pending_outbound:
            self.network.send_batch(
                sender_id,
                msgs,
                tick=tick,
                all_robot_ids=self.robot_ids,
                failed_ids=failed_after,
            )

        # 6. Audit ground-truth ownership reassignments, duplicate assignments, FD metrics, consistency
        self._audit_tick(tick, failed_after)

        # 7. Optional compact snapshot for replay / dashboard (always include final tick)
        if self.config.record_snapshots and (
            tick % self.config.snapshot_interval == 0
            or tick == self.config.duration_ticks - 1
        ):
            self.trace.snapshots.append(self._capture_snapshot(tick))

        # 8. Mission completion check (require at least one completed task; all-expired stays None)
        if (
            self.trace.mission_completion_tick is None
            and self.task_manager.all_non_expired_completed()
            and len(self.task_manager.completed_tasks()) > 0
        ):
            self.trace.mission_completion_tick = tick

        self.current_tick += 1
        if self.current_tick >= self.config.duration_ticks:
            self.finished = True
            self.trace.final_consistency = self._compute_assignment_consistency(failed_after)
            self.event_log.record(
                tick,
                EventType.SIM_END,
                data={
                    "ticks": self.current_tick,
                    "completed": len(self.task_manager.completed_tasks()),
                    "total_tasks": len(self.task_manager),
                },
            )
            return False
        return True

    def _handle_suspicion_trace_event(
        self, tick: int, observer_id: object, target_id: str, new_state: object
    ) -> None:
        if not isinstance(observer_id, str) or not isinstance(new_state, str):
            return
        if new_state == SuspicionState.CONFIRMED_FAILED.value:
            if not self.robots[target_id].is_failed():
                self.trace.false_failure_declarations += 1
            inc = self._open_failure_incident.get(target_id)
            if inc is not None and observer_id not in inc.observer_confirmed_at:
                inc.observer_confirmed_at[observer_id] = tick
        elif new_state in {SuspicionState.RECOVERED.value, SuspicionState.HEALTHY.value}:
            rinc = self._open_recovery_incident.get(target_id)
            if (
                rinc is not None
                and observer_id in rinc.affected_observers
                and observer_id not in rinc.observer_recovered_at
            ):
                rinc.observer_recovered_at[observer_id] = tick

    def _compute_assignment_consistency(self, failed_ids: frozenset[str]) -> float | None:
        from collections import Counter

        alive = [rid for rid in self.robot_ids if rid not in failed_ids]
        n = len(alive)
        if n < 2:
            return None
        beliefs = [self.robots[rid].get_owner_beliefs() for rid in alive]
        active_tids = [t.task_id for t in self.task_manager.active_tasks()]
        if not active_tids:
            return None
        pairs_per_task = n * (n - 1) // 2
        agree = 0
        for tid in active_tids:
            counts = Counter(b.get(tid) for b in beliefs)
            for c in counts.values():
                if c > 1:
                    agree += c * (c - 1) // 2
        return agree / (pairs_per_task * len(active_tids))

    def _audit_tick(self, tick: int, failed_ids: frozenset[str]) -> None:
        alive = [rid for rid in self.robot_ids if rid not in failed_ids]

        # Failure detection tick-pair confusion matrix (alive observers only)
        for obs_id in alive:
            fm = self.robots[obs_id].failure_monitor
            for target_id in self.robot_ids:
                if target_id == obs_id:
                    continue
                declared_failed = fm.get_state(target_id) == SuspicionState.CONFIRMED_FAILED
                actual_failed = target_id in failed_ids
                if declared_failed and actual_failed:
                    self.trace.fd_tp += 1
                elif declared_failed and not actual_failed:
                    self.trace.fd_fp += 1
                elif not declared_failed and actual_failed:
                    self.trace.fd_fn += 1
                else:
                    self.trace.fd_tn += 1

        # Ground-truth active ownership tracking for reassignment counts & duplicate assignment detection
        task_claimants: dict[str, list[str]] = {}
        for rid in alive:
            active_tid = self.robots[rid].state.active_task_id
            if active_tid is not None and active_tid in self.task_manager:
                gt_task = self.task_manager.get(active_tid)
                if not gt_task.is_terminal:
                    task_claimants.setdefault(active_tid, []).append(rid)

        cur_dup_pairs: set[tuple[str, str]] = set()
        cur_dup_tids: set[str] = set()
        dup_now = 0
        for tid, claimants in task_claimants.items():
            if len(claimants) > 1:
                dup_now += 1
                cur_dup_tids.add(tid)
                pair_key = (tid, ",".join(sorted(claimants)))
                cur_dup_pairs.add(pair_key)
                if pair_key not in self._prev_dup_pairs:
                    self.trace.duplicate_assignment_events += 1
                    self.event_log.record(
                        tick, EventType.DUPLICATE_ASSIGNMENT, tid, {"claimants": sorted(claimants)}
                    )
                if tid not in self._prev_dup_tids:
                    self.trace.duplicate_assignment_episodes += 1
            else:
                owner = claimants[0]
                prev_owner = self._prev_assigned_owners.get(tid)
                if prev_owner is not None and prev_owner != owner:
                    self.trace.reassignment_events += 1
                    self.event_log.record(
                        tick, EventType.TASK_REASSIGNED, tid, {"from": prev_owner, "to": owner}
                    )
                elif prev_owner is None:
                    self.event_log.record(tick, EventType.TASK_ASSIGNED, tid, {"owner": owner})
                self._prev_assigned_owners[tid] = owner
                gt_task = self.task_manager.get(tid)
                local_t = self.robots[owner].state.local_tasks.get(tid)
                local_epoch = local_t.epoch if local_t is not None else gt_task.epoch
                if not gt_task.is_terminal and gt_task.owner_id != owner:
                    gt_task.assign(owner, tick, epoch=max(gt_task.epoch, local_epoch))
        if dup_now > 0:
            self.trace.duplicate_assignment_ticks += 1
        self._prev_dup_pairs = cur_dup_pairs
        self._prev_dup_tids = cur_dup_tids

        # Consistency & convergence stability window (require >= 1 assigned active task for convergence)
        cons = self._compute_assignment_consistency(failed_ids)
        has_assigned_active = bool(task_claimants)
        if cons is not None:
            self.trace.consistency_sum += cons
            self.trace.consistency_samples += 1
            if cons >= 1.0 - 1e-9 and dup_now == 0 and has_assigned_active:
                self._stable_streak += 1
                if (
                    self.trace.convergence_tick is None
                    and self._stable_streak >= self.config.convergence_stability_window
                ):
                    self.trace.convergence_tick = max(
                        0, tick - self.config.convergence_stability_window + 1
                    )
                if self.trace.last_perturbation_heal_tick is not None:
                    self._post_heal_streak += 1
                    if (
                        self.trace.post_heal_convergence_tick is None
                        and self._post_heal_streak >= self.config.convergence_stability_window
                    ):
                        self.trace.post_heal_convergence_tick = max(
                            self.trace.last_perturbation_heal_tick,
                            tick - self.config.convergence_stability_window + 1,
                        )
            else:
                self._stable_streak = 0
                self._post_heal_streak = 0

    def _capture_snapshot(self, tick: int) -> SimulationSnapshot:
        failed_ids = self._failed_ids()
        robot_snaps = tuple(
            RobotSnapshot(
                robot_id=rid,
                position=self.robots[rid].position,
                operational_state=self.robots[rid].operational_state.value,
                battery_fraction=self.robots[rid].battery.fraction,
                active_task_id=self.robots[rid].state.active_task_id,
                assigned_tasks=tuple(self.robots[rid].state.assigned_tasks),
                completed_tasks=tuple(self.robots[rid].state.completed_tasks),
                suspicion_states={
                    pid: a.state.value
                    for pid, a in self.robots[rid].failure_monitor.assessments.items()
                },
                stale_yields=self.robots[rid].state.stale_yields,
                handoffs_sent=self.robots[rid].state.handoffs_sent,
                handoffs_received=self.robots[rid].state.handoffs_received,
            )
            for rid in self.robot_ids
        )
        task_snaps = tuple(
            TaskSnapshot(
                task_id=t.task_id,
                position=t.position,
                priority=t.priority,
                state=t.state.value,
                owner_id=t.owner_id,
                completed_by=t.completed_by,
                progress_fraction=t.progress_fraction,
                epoch=t.epoch,
                deadline=t.deadline,
                required_capabilities=tuple(sorted(t.required_capabilities)),
            )
            for t in self.task_manager.all_tasks()
        )
        net_snap = NetworkSnapshot(
            active_edges=tuple(self.network.active_edges()),
            connected_components=tuple(tuple(c) for c in self.network.connected_components()),
            partition_active=self.network.partitions.partition_active,
            isolated_robots=tuple(sorted(self.network.partitions.isolated_robots)),
            total_sent=self.network.stats.total_sent,
            total_delivered=self.network.stats.total_delivered,
            lost_channel=self.network.stats.lost_channel,
            lost_partition=self.network.stats.lost_partition,
            lost_bandwidth=self.network.stats.lost_bandwidth,
            lost_range=self.network.stats.lost_range,
        )
        claimants: dict[str, int] = {}
        for rid in self.robot_ids:
            if rid in failed_ids:
                continue
            tid = self.robots[rid].state.active_task_id
            if tid is not None and tid in self.task_manager and not self.task_manager.get(tid).is_terminal:
                claimants[tid] = claimants.get(tid, 0) + 1
        dup_now = sum(1 for c in claimants.values() if c > 1)
        return SimulationSnapshot(
            tick=tick,
            robots=robot_snaps,
            tasks=task_snaps,
            network=net_snap,
            completed_count=len(self.task_manager.completed_tasks()),
            expired_count=len(self.task_manager.expired_tasks()),
            duplicate_assignment_now=dup_now,
        )

    def run(self, max_ticks: int | None = None, *, stop_on_complete: bool = False) -> SimulationTrace:
        """Run the simulation sequentially until ``duration_ticks`` (or ``stop_on_complete``)."""
        steps = 0
        limit = max_ticks if max_ticks is not None else self.config.duration_ticks
        while not self.finished and steps < limit:
            self.step()
            steps += 1
            if stop_on_complete and self.trace.mission_completion_tick is not None:
                self.finished = True
                self.trace.final_consistency = self._compute_assignment_consistency(
                    self._failed_ids()
                )
                self.event_log.record(
                    self.trace.mission_completion_tick,
                    EventType.SIM_END,
                    data={
                        "ticks": self.current_tick,
                        "completed": len(self.task_manager.completed_tasks()),
                        "total_tasks": len(self.task_manager),
                        "stopped_on_complete": True,
                    },
                )
                break
        self.trace.final_consistency = self._compute_assignment_consistency(self._failed_ids())
        return self.trace

    def current_snapshot(self) -> SimulationSnapshot:
        """Capture an on-demand snapshot without retaining history in RAM."""
        return self._capture_snapshot(self.current_tick)
