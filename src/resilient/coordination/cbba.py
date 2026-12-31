"""Consensus-Based Bundle Algorithm (CBBA) per Choi, Brunet & How (2009).

Reference:
    H.-L. Choi, L. Brunet, and J. P. How, "Consensus-Based Decentralized Auctions
    for Robust Task Allocation," IEEE Transactions on Robotics, vol. 25, no. 4,
    pp. 912-926, Aug. 2009.

Documented extensions beyond base static CBBA (see docs/ALGORITHMS.md):
- Deterministic lexicographic robot_id tie-breaking within TIE_EPS = 1e-9.
- Epoch-versioned task release so recovery can reopen an unreachable robot's task.
- Completed-task tombstone gossip so reconnecting robots do not re-bid finished tasks.
- Optional locking of an active IN_PROGRESS task to avoid mid-execution abort churn.
"""

from __future__ import annotations

import math
from typing import Any

from resilient.agents.battery import BatteryModel
from resilient.communication.message import Message, MessageType
from resilient.coordination.base_allocator import BaseAllocator
from resilient.coordination.consensus import TIE_EPS, ConsensusState, apply_cbba_table_1_rule
from resilient.core.configuration import CoordinationConfig
from resilient.environment.obstacles import Point2D
from resilient.tasks.task import Task
from resilient.tasks.task_state import TaskState


class CBBAAllocator(BaseAllocator):
    """Per-agent CBBA implementation with exact Table I conflict resolution."""

    def __init__(self, robot_id: str, config: CoordinationConfig) -> None:
        self.robot_id = robot_id
        self.config = config
        self.max_bundle_size = config.cbba_max_bundle_size
        self.bundle: list[str] = []  # b_i (insertion order)
        self.path: list[str] = []  # p_i (execution order)
        self.consensus = ConsensusState(agent_id=robot_id)
        self._last_broadcast_tick: int = -10**9
        self._dirty: bool = True
        self._active_locked_task: str | None = None
        self._yielded_epochs: dict[str, int] = {}

    def score_path(
        self,
        *,
        path: list[str],
        robot_pos: Point2D,
        robot_caps: frozenset[str],
        speed: float,
        work_rate: float,
        battery: BatteryModel,
        known_tasks: dict[str, Task],
        current_tick: int,
    ) -> float:
        """Compute time-discounted DMG path score ``S_i(p_i)``.

        Returns ``-math.inf`` if any task in ``path`` violates capability, deadline,
        or hard battery constraint.
        """
        cfg = self.config.cost
        cur_x, cur_y = robot_pos
        rel_time = 0.0
        total_score = 0.0
        energy_needed = 0.0
        v = speed if speed > 1e-6 else 1e-6
        wr = work_rate if work_rate > 1e-6 else 1e-6
        prio_w = cfg.priority_weight
        spec_bonus = cfg.specialist_bonus
        discount_factor = cfg.discount_factor
        travel_w = cfg.cbba_travel_cost_weight
        enforce_dl = cfg.enforce_deadlines
        enforce_bat = cfg.enforce_battery_constraint
        move_drain = battery.move_drain_per_unit
        work_drain = battery.work_drain_per_unit
        reserve_frac = cfg.battery_reserve_fraction
        n_caps = len(robot_caps)

        for tid in path:
            task = known_tasks.get(tid)
            if task is None or task.is_terminal:
                return -math.inf
            req = task.required_capabilities
            if req and not req.issubset(robot_caps):
                return -math.inf
            eff = 1.0 + spec_bonus * max(0, n_caps - len(req)) if spec_bonus else 1.0
            tx, ty = task.position
            dist = math.hypot(tx - cur_x, ty - cur_y)
            travel_time = dist / v
            arrival_rel = rel_time + travel_time
            remaining_work = task.execution_cost - task.progress
            if remaining_work < 0.0:
                remaining_work = 0.0
            exec_time = remaining_work / max(eff * wr, 1e-6)

            if enforce_dl and task.deadline is not None and current_tick + arrival_rel + exec_time > task.deadline + 1e-9:
                return -math.inf

            if enforce_bat:
                energy_needed += dist * move_drain + remaining_work * work_drain
                if not battery.can_afford(energy_needed, reserve_fraction=reserve_frac):
                    return -math.inf

            reward = prio_w * task.priority * eff
            discount = discount_factor ** (arrival_rel if arrival_rel > 0.0 else 0.0)
            total_score += reward * discount - travel_w * dist

            rel_time = arrival_rel + exec_time
            cur_x, cur_y = tx, ty

        return total_score

    def _marginal_gain(
        self,
        *,
        task_id: str,
        robot_pos: Point2D,
        robot_caps: frozenset[str],
        speed: float,
        work_rate: float,
        battery: BatteryModel,
        known_tasks: dict[str, Task],
        current_tick: int,
        base_score: float,
        lock_first: bool,
    ) -> tuple[float, int]:
        """Compute ``c_ij = max_n [S_i(p_i (+) _n j) - S_i(p_i)]`` and optimal index ``n*``."""
        start_idx = 1 if (lock_first and self.path) else 0
        best_gain = -math.inf
        best_idx = start_idx
        for idx in range(start_idx, len(self.path) + 1):
            candidate = self.path[:idx] + [task_id] + self.path[idx:]
            s_new = self.score_path(
                path=candidate,
                robot_pos=robot_pos,
                robot_caps=robot_caps,
                speed=speed,
                work_rate=work_rate,
                battery=battery,
                known_tasks=known_tasks,
                current_tick=current_tick,
            )
            if not math.isfinite(s_new):
                continue
            gain = s_new - base_score
            if gain > best_gain + TIE_EPS:
                best_gain = gain
                best_idx = idx
        return (best_gain, best_idx)

    def _bid_valid(self, task_id: str, bid: float) -> bool:
        if not math.isfinite(bid) or bid <= 0.0:
            return False
        cur_y = self.consensus.winning_bids.get(task_id, 0.0)
        cur_z = self.consensus.winning_agents.get(task_id)
        if cur_z is None:
            return True
        if bid > cur_y + TIE_EPS:
            return True
        return abs(bid - cur_y) <= TIE_EPS and self.robot_id < cur_z

    def build_bundle(
        self,
        *,
        tick: int,
        robot_pos: Point2D,
        robot_caps: frozenset[str],
        speed: float,
        work_rate: float,
        battery: BatteryModel,
        known_tasks: dict[str, Task],
        active_task_id: str | None = None,
    ) -> bool:
        """CBBA Phase 1: greedily insert highest valid marginal-gain tasks up to ``L_t``."""
        lock_first = (
            self.config.cbba_lock_in_progress
            and active_task_id is not None
            and bool(self.path)
            and self.path[0] == active_task_id
        )
        changed = False
        while len(self.bundle) < self.max_bundle_size:
            base_score = self.score_path(
                path=self.path,
                robot_pos=robot_pos,
                robot_caps=robot_caps,
                speed=speed,
                work_rate=work_rate,
                battery=battery,
                known_tasks=known_tasks,
                current_tick=tick,
            )
            if not math.isfinite(base_score):
                break

            best_tid: str | None = None
            best_gain = 0.0
            best_idx = 0

            bundle_set = set(self.bundle)
            completed_map = self.consensus.completed_tasks
            for tid in sorted(known_tasks):
                if tid in bundle_set or tid in completed_map:
                    continue
                if (
                    tid in self._yielded_epochs
                    and self.consensus.task_epochs.get(tid, 0) <= self._yielded_epochs[tid]
                    and self.consensus.winning_agents.get(tid) is not None
                ):
                    continue
                task = known_tasks[tid]
                if task.is_terminal or task.release_time > tick:
                    continue
                req = task.required_capabilities
                if req and not req.issubset(robot_caps):
                    continue
                self.consensus.ensure_task(tid)
                gain, idx = self._marginal_gain(
                    task_id=tid,
                    robot_pos=robot_pos,
                    robot_caps=robot_caps,
                    speed=speed,
                    work_rate=work_rate,
                    battery=battery,
                    known_tasks=known_tasks,
                    current_tick=tick,
                    base_score=base_score,
                    lock_first=lock_first,
                )
                if not self._bid_valid(tid, gain):
                    continue
                if (
                    best_tid is None
                    or gain > best_gain + TIE_EPS
                    or (abs(gain - best_gain) <= TIE_EPS and tid < best_tid)
                ):
                    best_tid = tid
                    best_gain = gain
                    best_idx = idx

            if best_tid is None:
                break

            self.bundle.append(best_tid)
            self.path.insert(best_idx, best_tid)
            self.consensus.winning_bids[best_tid] = best_gain
            self.consensus.winning_agents[best_tid] = self.robot_id
            self.consensus.timestamps[self.robot_id] = tick
            changed = True

        if changed:
            self._dirty = True
        return changed

    def _release_outbid_tasks(self, *, locked_task_id: str | None = None) -> bool:
        """Release the first outbid task in ``bundle`` and every subsequent task."""
        cut_idx: int | None = None
        for idx, tid in enumerate(self.bundle):
            if tid == locked_task_id:
                continue
            if self.consensus.winning_agents.get(tid) != self.robot_id:
                cut_idx = idx
                break
        if cut_idx is None:
            return False

        # Tasks AFTER cut_idx must reset local winning entries if we still thought we won them
        released = self.bundle[cut_idx:]
        for offset, tid in enumerate(released):
            if tid == locked_task_id:
                continue
            if offset > 0 and self.consensus.winning_agents.get(tid) == self.robot_id:
                self.consensus.clear_task_bid(tid)
        removed_set = {tid for tid in released if tid != locked_task_id}
        self.bundle = [tid for tid in self.bundle if tid not in removed_set]
        self.path = [tid for tid in self.path if tid not in removed_set]
        self._dirty = True
        return bool(removed_set)

    def _remove_single_task(self, task_id: str) -> None:
        locked = (
            self._active_locked_task
            if (self.config.cbba_lock_in_progress and self._active_locked_task != task_id)
            else None
        )
        if task_id in self.bundle:
            idx = self.bundle.index(task_id)
            tail = self.bundle[idx + 1 :]
            keep_locked = locked is not None and locked in tail
            for tid in tail:
                if tid == locked:
                    continue
                if self.consensus.winning_agents.get(tid) == self.robot_id:
                    self.consensus.clear_task_bid(tid)
            new_bundle = self.bundle[:idx]
            if keep_locked and locked is not None:
                new_bundle.append(locked)
            self.bundle = new_bundle
            drop = {task_id} | {tid for tid in tail if tid != locked}
            self.path = [tid for tid in self.path if tid not in drop]
            self._dirty = True
        elif task_id in self.path:
            self.path.remove(task_id)
            self._dirty = True

    def _purge_invalid_tasks(self, known_tasks: dict[str, Task], completed_task_ids: set[str]) -> None:
        for tid in list(completed_task_ids):
            if tid not in self.consensus.completed_tasks:
                t = known_tasks.get(tid)
                by = t.completed_by if (t and t.completed_by) else (self.consensus.winning_agents.get(tid) or "")
                at = t.completed_at if (t and t.completed_at is not None) else 0
                if by:
                    self.consensus.completed_tasks[tid] = (by, at)
                    self.consensus.winning_bids[tid] = 0.0
                    self.consensus.winning_agents[tid] = by
            if tid in self.bundle or tid in self.path:
                self._remove_single_task(tid)

        for tid in list(self.bundle):
            t = known_tasks.get(tid)
            if t is None or t.is_terminal:
                self._remove_single_task(tid)

    def build_consensus_message(self, tick: int, seq_allocator: Any) -> Message:
        """Create a broadcast CBBA consensus message carrying ``(y, z, s, epochs, completed)``."""
        seq = seq_allocator.allocate_msg_seq()
        self.consensus.timestamps[self.robot_id] = max(
            self.consensus.timestamps.get(self.robot_id, -1), tick
        )
        size = max(128, 64 + 28 * len(self.consensus.winning_agents) + 20 * len(self.consensus.timestamps))
        return Message(
            msg_id=f"{self.robot_id}:cbba:{seq}",
            sender_id=self.robot_id,
            receiver_id=None,
            msg_type=MessageType.CBBA_CONSENSUS,
            payload={
                "winning_bids": dict(self.consensus.winning_bids),
                "winning_agents": dict(self.consensus.winning_agents),
                "timestamps": dict(self.consensus.timestamps),
                "task_epochs": dict(self.consensus.task_epochs),
                "completed_tasks": {
                    tid: [by, at] for tid, (by, at) in self.consensus.completed_tasks.items()
                },
            },
            send_time=tick,
            seq_num=seq,
            size_bytes=size,
        )

    def handle_message(self, msg: Message, tick: int) -> bool:
        """CBBA Phase 2: apply exact Table I conflict resolution on an incoming message."""
        if msg.msg_type != MessageType.CBBA_CONSENSUS:
            return False

        sender_id = msg.sender_id
        y_k: dict[str, float] = {k: float(v) for k, v in msg.payload.get("winning_bids", {}).items()}
        z_k: dict[str, str | None] = dict(msg.payload.get("winning_agents", {}))
        s_k: dict[str, int] = {k: int(v) for k, v in msg.payload.get("timestamps", {}).items()}
        epochs_k: dict[str, int] = {k: int(v) for k, v in msg.payload.get("task_epochs", {}).items()}
        comp_raw: dict[str, list[Any]] = msg.payload.get("completed_tasks", {})
        comp_k = {tid: (str(val[0]), int(val[1])) for tid, val in comp_raw.items()}

        changed = False
        newly_done = self.consensus.merge_completed(comp_k)
        for tid in newly_done:
            if tid in self.bundle or tid in self.path:
                self._remove_single_task(tid)
            changed = True

        w_bids = self.consensus.winning_bids
        w_agents = self.consensus.winning_agents
        t_epochs = self.consensus.task_epochs
        s_i = self.consensus.timestamps
        completed_map = self.consensus.completed_tasks
        all_tasks = set(w_agents.keys()) | set(z_k.keys()) | set(y_k.keys())
        epoch_overridden: set[str] = set()
        for tid in sorted(all_tasks):
            if tid in completed_map:
                continue
            if tid not in w_bids:
                w_bids[tid] = 0.0
                w_agents[tid] = None
                t_epochs.setdefault(tid, 0)

            ek = epochs_k.get(tid, 0)
            ei = t_epochs.get(tid, 0)
            if ek < ei:
                continue
            if ek > ei:
                t_epochs[tid] = ek
                w_bids[tid] = y_k.get(tid, 0.0)
                w_agents[tid] = z_k.get(tid)
                self._yielded_epochs.pop(tid, None)
                epoch_overridden.add(tid)
                changed = True
                continue

            # Guard against non-FIFO stale snapshots from the same sender inside the same epoch
            # (strictly newer epochs above and monotonic tombstones above still apply).
            if msg.send_time < s_i.get(sender_id, -1):
                continue

            z_kj = z_k.get(tid)
            y_kj = y_k.get(tid, 0.0)
            z_ij = w_agents.get(tid)
            y_ij = w_bids.get(tid, 0.0)
            # Fast no-op guard: identical owner, bid, and sender is not strictly fresher on that owner
            if z_kj == z_ij and abs(y_kj - y_ij) <= TIE_EPS and (z_kj is None or s_k.get(z_kj, -1) <= s_i.get(z_kj, -1)):
                continue

            if (
                self.config.cbba_lock_in_progress
                and tid == self._active_locked_task
                and z_ij == self.robot_id
            ):
                # Execution lock shields an active IN_PROGRESS task from same-epoch CBBA
                # outbids/resets; strictly newer epochs (ek > ei) and completion tombstones
                # handled above still preempt it (lock != permanent ownership).
                continue

            action = apply_cbba_table_1_rule(
                receiver_id=self.robot_id,
                sender_id=sender_id,
                z_kj=z_kj,
                y_kj=y_kj,
                z_ij=z_ij,
                y_ij=y_ij,
                s_k=s_k,
                s_i=s_i,
            )
            if action == "UPDATE":
                if z_ij != z_kj or abs(y_ij - y_kj) > TIE_EPS:
                    changed = True
                w_bids[tid] = y_kj
                w_agents[tid] = z_kj
            elif action == "RESET":
                if z_ij is not None or y_ij != 0.0:
                    changed = True
                w_bids[tid] = 0.0
                w_agents[tid] = None

        self.consensus.update_timestamps(sender_id, s_k, msg.send_time)
        if (
            self._active_locked_task is not None
            and self._active_locked_task in epoch_overridden
            and w_agents.get(self._active_locked_task) != self.robot_id
        ):
            self._active_locked_task = None
        if self._release_outbid_tasks(locked_task_id=self._active_locked_task):
            changed = True
        if changed:
            self._dirty = True
        return changed

    def step(
        self,
        *,
        tick: int,
        robot_pos: Point2D,
        robot_caps: frozenset[str],
        speed: float,
        work_rate: float,
        battery: BatteryModel,
        known_tasks: dict[str, Task],
        active_task_id: str | None,
        completed_task_ids: set[str],
        seq_allocator: Any,
    ) -> tuple[list[str], list[Message]]:
        for tid, task in known_tasks.items():
            self.consensus.ensure_task(tid)
            if task.state == TaskState.COMPLETED and task.completed_by:
                self.notify_task_completed(
                    tid,
                    task.completed_by,
                    task.completed_at if task.completed_at is not None else 0,
                )
                continue
            if task.epoch > self.consensus.task_epochs.get(tid, 0):
                self.consensus.task_epochs[tid] = task.epoch
                self.consensus.clear_task_bid(tid)
                self._yielded_epochs.pop(tid, None)
                if tid in self.bundle or tid in self.path:
                    self._remove_single_task(tid)
                self._dirty = True

        self._purge_invalid_tasks(known_tasks, completed_task_ids)
        lock_tid = active_task_id if (self.config.cbba_lock_in_progress and active_task_id in self.path) else None
        self._active_locked_task = lock_tid
        self._release_outbid_tasks(locked_task_id=lock_tid)
        # Populate a real marginal-gain bid for any self-owned task adopted via handoff/reconciliation.
        for tid in list(self.bundle):
            if (
                self.consensus.winning_agents.get(tid) == self.robot_id
                and self.consensus.winning_bids.get(tid, 0.0) <= 0.0
                and tid in self.path
            ):
                s_with = self.score_path(
                    path=self.path,
                    robot_pos=robot_pos,
                    robot_caps=robot_caps,
                    speed=speed,
                    work_rate=work_rate,
                    battery=battery,
                    known_tasks=known_tasks,
                    current_tick=tick,
                )
                path_without = [p for p in self.path if p != tid]
                s_without = (
                    0.0
                    if not path_without
                    else self.score_path(
                        path=path_without,
                        robot_pos=robot_pos,
                        robot_caps=robot_caps,
                        speed=speed,
                        work_rate=work_rate,
                        battery=battery,
                        known_tasks=known_tasks,
                        current_tick=tick,
                    )
                )
                gain = s_with - s_without
                if not math.isfinite(gain):
                    gain = self.score_path(
                        path=[tid],
                        robot_pos=robot_pos,
                        robot_caps=robot_caps,
                        speed=speed,
                        work_rate=work_rate,
                        battery=battery,
                        known_tasks=known_tasks,
                        current_tick=tick,
                    )
                if math.isfinite(gain) and gain > 0.0:
                    self.consensus.winning_bids[tid] = gain
                    self._dirty = True
        self.build_bundle(
            tick=tick,
            robot_pos=robot_pos,
            robot_caps=robot_caps,
            speed=speed,
            work_rate=work_rate,
            battery=battery,
            known_tasks=known_tasks,
            active_task_id=lock_tid,
        )

        outgoing: list[Message] = []
        should_send = (
            self._dirty or tick - self._last_broadcast_tick >= self.config.cbba_consensus_interval * 5
        ) and (tick - self._last_broadcast_tick >= self.config.cbba_consensus_interval)
        if should_send and known_tasks:
            outgoing.append(self.build_consensus_message(tick, seq_allocator))
            self._last_broadcast_tick = tick
            self._dirty = False

        return (list(self.path), outgoing)

    def get_owner_beliefs(self) -> dict[str, str | None]:
        return dict(self.consensus.winning_agents)

    def get_task_epochs(self) -> dict[str, int]:
        return dict(self.consensus.task_epochs)

    def get_completed_tasks(self) -> dict[str, tuple[str, int]]:
        return dict(self.consensus.completed_tasks)

    def set_active_lock(self, task_id: str | None) -> None:
        self._active_locked_task = (
            task_id
            if (self.config.cbba_lock_in_progress and task_id is not None and task_id in self.path)
            else None
        )

    def notify_task_released(self, task_id: str, new_epoch: int, tick: int) -> None:
        """Apply a release only when ``new_epoch`` strictly exceeds the local task epoch.

        Duplicate, stale, and post-reassignment releases (``new_epoch <= current_epoch``)
        are idempotent no-ops so valid bids established at the current epoch cannot be wiped.
        Completed tasks are protected by their monotonic tombstone.
        """
        if task_id in self.consensus.completed_tasks:
            return
        self.consensus.ensure_task(task_id)
        cur_epoch = self.consensus.task_epochs.get(task_id, 0)
        if new_epoch <= cur_epoch:
            return
        self.consensus.task_epochs[task_id] = new_epoch
        self.consensus.clear_task_bid(task_id)
        self._yielded_epochs.pop(task_id, None)
        if task_id in self.bundle or task_id in self.path:
            self._remove_single_task(task_id)
        if self._active_locked_task == task_id:
            self._active_locked_task = None
        self.consensus.timestamps[self.robot_id] = max(
            self.consensus.timestamps.get(self.robot_id, -1), tick
        )
        self._dirty = True

    def notify_task_completed(self, task_id: str, completed_by: str, tick: int) -> None:
        """Record tombstone monotonically under earliest ``(tick, completed_by)``."""
        self.consensus.ensure_task(task_id)
        existing = self.consensus.completed_tasks.get(task_id)
        if existing is not None and (tick, completed_by) >= (existing[1], existing[0]):
            if task_id in self.bundle or task_id in self.path:
                self._remove_single_task(task_id)
            if self._active_locked_task == task_id:
                self._active_locked_task = None
            return
        self.consensus.completed_tasks[task_id] = (completed_by, tick)
        self.consensus.winning_bids[task_id] = 0.0
        self.consensus.winning_agents[task_id] = completed_by
        if task_id in self.bundle or task_id in self.path:
            self._remove_single_task(task_id)
        if self._active_locked_task == task_id:
            self._active_locked_task = None
        self.consensus.timestamps[self.robot_id] = max(
            self.consensus.timestamps.get(self.robot_id, -1), tick
        )
        self._dirty = True

    def force_yield_task(
        self, task_id: str, winning_owner: str | None, new_epoch: int, tick: int
    ) -> None:
        """Apply reconciliation or handoff decision without regressing epoch or dropping adopted task."""
        self.consensus.ensure_task(task_id)
        cur_epoch = self.consensus.task_epochs.get(task_id, 0)
        cur_owner = self.consensus.winning_agents.get(task_id)
        if new_epoch < cur_epoch:
            return
        if (
            new_epoch == cur_epoch
            and winning_owner == cur_owner
            and (winning_owner != self.robot_id or (task_id in self.bundle and task_id in self.path))
        ):
            return
        self.consensus.task_epochs[task_id] = new_epoch
        if winning_owner != self.robot_id:
            self.consensus.winning_agents[task_id] = winning_owner
            self.consensus.winning_bids[task_id] = 0.0
            if winning_owner is not None:
                self._yielded_epochs[task_id] = max(
                    self._yielded_epochs.get(task_id, -1), new_epoch
                )
            else:
                self._yielded_epochs.pop(task_id, None)
            if task_id in self.bundle or task_id in self.path:
                self._remove_single_task(task_id)
            if self._active_locked_task == task_id:
                self._active_locked_task = None
        else:
            self._yielded_epochs.pop(task_id, None)
            self.consensus.winning_agents[task_id] = self.robot_id
            if new_epoch > cur_epoch or cur_owner != self.robot_id:
                self.consensus.winning_bids[task_id] = 0.0
            locked = (
                self._active_locked_task
                if (self.config.cbba_lock_in_progress and self._active_locked_task != task_id)
                else None
            )
            if task_id not in self.bundle:
                while len(self.bundle) >= self.max_bundle_size:
                    evict_idx: int | None = None
                    for bi in range(len(self.bundle) - 1, -1, -1):
                        if self.bundle[bi] != locked:
                            evict_idx = bi
                            break
                    if evict_idx is None:
                        evict_idx = len(self.bundle) - 1
                    evicted = self.bundle.pop(evict_idx)
                    if evicted in self.path:
                        self.path.remove(evicted)
                    if evicted == self._active_locked_task:
                        self._active_locked_task = None
                        locked = None
                    if self.consensus.winning_agents.get(evicted) == self.robot_id:
                        self.consensus.clear_task_bid(evicted)
                insert_b = 1 if (locked is not None and self.bundle and self.bundle[0] == locked) else 0
                self.bundle.insert(insert_b, task_id)
            if task_id in self.path:
                self.path.remove(task_id)
            insert_p = 1 if (locked is not None and self.path and self.path[0] == locked) else 0
            self.path.insert(insert_p, task_id)
        self.consensus.timestamps[self.robot_id] = max(
            self.consensus.timestamps.get(self.robot_id, -1), tick
        )
        self._dirty = True

    def reset(self) -> None:
        self.bundle.clear()
        self.path.clear()
        self.consensus = ConsensusState(agent_id=self.robot_id)
        self._active_locked_task = None
        self._yielded_epochs.clear()
        self._last_broadcast_tick = -10**9
        self._dirty = True
