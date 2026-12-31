"""Decentralized greedy task allocator with message-based claim resolution."""

from __future__ import annotations

import math
from typing import Any

from resilient.agents.battery import BatteryModel
from resilient.communication.message import Message, MessageType
from resilient.coordination.base_allocator import BaseAllocator, compute_greedy_cost
from resilient.core.configuration import CoordinationConfig
from resilient.environment.obstacles import Point2D
from resilient.tasks.task import Task
from resilient.tasks.task_state import TaskState


class GreedyAllocator(BaseAllocator):
    """Single-task myopic greedy allocator communicating claims via ``GREEDY_CLAIM``."""

    def __init__(self, robot_id: str, config: CoordinationConfig) -> None:
        self.robot_id = robot_id
        self.config = config
        self._current_task: str | None = None
        self._current_cost: float = math.inf
        self._owner_beliefs: dict[str, str | None] = {}
        self._claim_costs: dict[str, float] = {}
        self._task_epochs: dict[str, int] = {}
        self._completed: set[str] = set()
        self._completed_records: dict[str, tuple[str, int]] = {}
        self._last_claim_tick: int = -10**9

    def _claim_beats(
        self,
        cost_a: float,
        agent_a: str,
        cost_b: float,
        agent_b: str | None,
    ) -> bool:
        if agent_b is None:
            return True
        if cost_a < cost_b - 1e-9:
            return True
        if abs(cost_a - cost_b) <= 1e-9:
            return agent_a < agent_b
        return False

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
        self._completed.update(completed_task_ids)
        for tid in completed_task_ids:
            if self._current_task == tid:
                self._current_task = None
                self._current_cost = math.inf

        for tid, task in known_tasks.items():
            if task.epoch > self._task_epochs.get(tid, 0):
                self._task_epochs[tid] = task.epoch
                self._owner_beliefs[tid] = None
                self._claim_costs.pop(tid, None)
                if self._current_task == tid:
                    self._current_task = None
                    self._current_cost = math.inf
            if task.state == TaskState.COMPLETED and task.completed_by is not None:
                self.notify_task_completed(
                    tid,
                    task.completed_by,
                    task.completed_at if task.completed_at is not None else 0,
                )

        # Keep current valid task if still owned, unfinished, and feasible
        if self._current_task is not None:
            cur = known_tasks.get(self._current_task)
            if cur is None or cur.is_terminal or self._current_task in self._completed or self._owner_beliefs.get(self._current_task) not in {None, self.robot_id}:
                self._current_task = None
                self._current_cost = math.inf
            elif cur is not None:
                recomputed = compute_greedy_cost(
                    robot_pos=robot_pos,
                    robot_caps=robot_caps,
                    battery=battery,
                    task=cur,
                    cfg=self.config.cost,
                    speed=speed,
                    current_tick=tick,
                )
                if not math.isfinite(recomputed):
                    if self._owner_beliefs.get(self._current_task) == self.robot_id:
                        self._owner_beliefs[self._current_task] = None
                    self._claim_costs.pop(self._current_task, None)
                    self._current_task = None
                    self._current_cost = math.inf
                else:
                    self._current_cost = recomputed
                    self._claim_costs[self._current_task] = recomputed

        # Pick best unassigned feasible task if currently idle
        if self._current_task is None:
            best_tid: str | None = None
            best_cost = math.inf
            for tid in sorted(known_tasks):
                if tid in self._completed:
                    continue
                task = known_tasks[tid]
                if task.is_terminal or task.release_time > tick:
                    continue
                if self._owner_beliefs.get(tid) not in {None, self.robot_id}:
                    continue
                cost = compute_greedy_cost(
                    robot_pos=robot_pos,
                    robot_caps=robot_caps,
                    battery=battery,
                    task=task,
                    cfg=self.config.cost,
                    speed=speed,
                    current_tick=tick,
                )
                if math.isfinite(cost) and (
                    cost < best_cost - 1e-9 or (abs(cost - best_cost) <= 1e-9 and (best_tid is None or tid < best_tid))
                ):
                    best_tid = tid
                    best_cost = cost
            if best_tid is not None:
                self._current_task = best_tid
                self._current_cost = best_cost
                self._owner_beliefs[best_tid] = self.robot_id
                self._claim_costs[best_tid] = best_cost

        outgoing: list[Message] = []
        if self._current_task is not None and (
            tick - self._last_claim_tick >= self.config.greedy_claim_interval
        ):
            seq = seq_allocator.allocate_msg_seq()
            outgoing.append(
                Message(
                    msg_id=f"{self.robot_id}:gr:{seq}",
                    sender_id=self.robot_id,
                    receiver_id=None,
                    msg_type=MessageType.GREEDY_CLAIM,
                    payload={
                        "task_id": self._current_task,
                        "cost": self._current_cost,
                        "epoch": self._task_epochs.get(self._current_task, 0),
                    },
                    send_time=tick,
                    seq_num=seq,
                    epoch=self._task_epochs.get(self._current_task, 0),
                )
            )
            self._last_claim_tick = tick

        assigned = [self._current_task] if self._current_task is not None else []
        return (assigned, outgoing)

    def handle_message(self, msg: Message, tick: int) -> bool:
        if msg.msg_type != MessageType.GREEDY_CLAIM:
            return False
        tid = str(msg.payload["task_id"])
        if tid in self._completed:
            return False
        incoming_epoch = int(msg.payload.get("epoch", 0))
        local_epoch = self._task_epochs.get(tid, 0)
        if incoming_epoch < local_epoch:
            return False
        incoming_cost = float(msg.payload["cost"])
        sender = msg.sender_id

        if incoming_epoch > local_epoch:
            self._task_epochs[tid] = incoming_epoch
            self._owner_beliefs[tid] = sender
            self._claim_costs[tid] = incoming_cost
            if self._current_task == tid and sender != self.robot_id:
                self._current_task = None
                self._current_cost = math.inf
            return True

        cur_owner = self._owner_beliefs.get(tid)
        cur_cost = self._claim_costs.get(tid, math.inf)
        if sender == cur_owner:
            self._claim_costs[tid] = incoming_cost
            return False
        if self._claim_beats(incoming_cost, sender, cur_cost, cur_owner):
            self._owner_beliefs[tid] = sender
            self._claim_costs[tid] = incoming_cost
            if self._current_task == tid and sender != self.robot_id:
                self._current_task = None
                self._current_cost = math.inf
            return True
        return False

    def get_owner_beliefs(self) -> dict[str, str | None]:
        return dict(self._owner_beliefs)

    def get_task_epochs(self) -> dict[str, int]:
        return dict(self._task_epochs)

    def get_completed_tasks(self) -> dict[str, tuple[str, int]]:
        return dict(self._completed_records)

    def notify_task_released(self, task_id: str, new_epoch: int, tick: int) -> None:
        if task_id in self._completed:
            return
        if new_epoch <= self._task_epochs.get(task_id, 0):
            return
        self._task_epochs[task_id] = new_epoch
        self._owner_beliefs[task_id] = None
        self._claim_costs.pop(task_id, None)
        if self._current_task == task_id:
            self._current_task = None
            self._current_cost = math.inf

    def notify_task_completed(self, task_id: str, completed_by: str, tick: int) -> None:
        existing = self._completed_records.get(task_id)
        if existing is not None and (tick, completed_by) >= (existing[1], existing[0]):
            if self._current_task == task_id:
                self._current_task = None
                self._current_cost = math.inf
            return
        self._completed.add(task_id)
        self._completed_records[task_id] = (completed_by, tick)
        self._owner_beliefs[task_id] = completed_by
        if self._current_task == task_id:
            self._current_task = None
            self._current_cost = math.inf

    def force_yield_task(self, task_id: str, winning_owner: str | None, new_epoch: int, tick: int) -> None:
        cur_epoch = self._task_epochs.get(task_id, 0)
        if new_epoch < cur_epoch:
            return
        if (
            new_epoch == cur_epoch
            and winning_owner == self._owner_beliefs.get(task_id)
            and (winning_owner != self.robot_id or self._current_task == task_id)
        ):
            return
        self._task_epochs[task_id] = new_epoch
        self._owner_beliefs[task_id] = winning_owner
        if winning_owner == self.robot_id:
            if self._current_task is not None and self._current_task != task_id:
                old_tid = self._current_task
                if self._owner_beliefs.get(old_tid) == self.robot_id:
                    self._owner_beliefs[old_tid] = None
                self._claim_costs.pop(old_tid, None)
            self._current_task = task_id
            self._current_cost = math.inf
            self._claim_costs.pop(task_id, None)
        elif self._current_task == task_id:
            self._current_task = None
            self._current_cost = math.inf

    def reset(self) -> None:
        self._current_task = None
        self._current_cost = math.inf
        self._owner_beliefs.clear()
        self._claim_costs.clear()
        self._task_epochs.clear()
        self._completed.clear()
        self._completed_records.clear()
        self._last_claim_tick = -10**9

