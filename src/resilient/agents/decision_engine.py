"""Agent-local per-tick decision engine enforcing message-only coordination."""

from __future__ import annotations

from resilient.agents.battery import BatteryModel
from resilient.agents.capabilities import capability_efficiency, has_required_capabilities
from resilient.agents.perception import LocalObservation, RobotAction
from resilient.agents.robot_state import (
    CommHistoryEntry,
    NeighborRecord,
    OperationalState,
    RobotInternalState,
)
from resilient.communication.message import DEFAULT_MESSAGE_BYTES, Message, MessageType
from resilient.coordination.assignment_manager import AssignmentManager
from resilient.coordination.base_allocator import BaseAllocator
from resilient.core.configuration import SimulationConfig
from resilient.environment.map import euclidean_distance
from resilient.fault_detection.failure_monitor import FailureMonitor
from resilient.fault_detection.suspicion_state import SuspicionState
from resilient.recovery.handoff import HandoffProtocol
from resilient.recovery.reconciliation import ReconciliationEngine
from resilient.recovery.task_lease import LeaseManager
from resilient.recovery.task_reallocation import TaskReallocationPolicy
from resilient.tasks.task_state import TaskState


class DecisionEngine:
    """Runs one robot's local control, coordination, fault-detection, and recovery step."""

    def __init__(
        self,
        *,
        robot_id: str,
        config: SimulationConfig,
        allocator: BaseAllocator,
        assignment_manager: AssignmentManager,
        failure_monitor: FailureMonitor,
        lease_manager: LeaseManager,
        reallocation_policy: TaskReallocationPolicy,
        handoff: HandoffProtocol,
        reconciler: ReconciliationEngine,
    ) -> None:
        self.robot_id = robot_id
        self.config = config
        self.allocator = allocator
        self.assignments = assignment_manager
        self.failure_monitor = failure_monitor
        self.leases = lease_manager
        self.realloc = reallocation_policy
        self.handoff = handoff
        self.reconciler = reconciler
        self._last_heartbeat_tx: int = -10**9
        self._last_reconcile_tx: int = 0
        self._completed_local: set[str] = set()
        self._accepted_handoffs: dict[str, tuple[str, int]] = {}
        self._was_isolated: bool = False
        self._recovering_tick: int | None = None

    def step(
        self,
        state: RobotInternalState,
        battery: BatteryModel,
        obs: LocalObservation,
    ) -> RobotAction:
        """Execute a single local decision tick using ONLY ``state``, ``battery``, and ``obs``."""
        tick = obs.tick
        outgoing: list[Message] = []
        emitted: list[tuple[str, str | None, dict[str, object]]] = []

        # 0. Ingest newly discovered tasks (cloned) & expired task notices
        for new_task in obs.discovered_tasks:
            if new_task.task_id not in state.local_tasks:
                state.local_tasks[new_task.task_id] = new_task.clone()
                self.assignments.ensure(new_task.task_id)

        for exp_id in obs.expired_task_ids:
            lt = state.local_tasks.get(exp_id)
            if lt is not None and not lt.is_terminal:
                lt.expire()
                self.leases.remove(exp_id)
                if state.active_task_id == exp_id:
                    state.active_task_id = None

        # 1. Process incoming delivered messages (sync active IN_PROGRESS lock before ANY handler runs)
        active_pre = state.local_tasks.get(state.active_task_id) if state.active_task_id else None
        self.allocator.set_active_lock(
            state.active_task_id
            if (
                active_pre is not None
                and active_pre.state == TaskState.IN_PROGRESS
                and active_pre.owner_id == self.robot_id
            )
            else None
        )
        reconnected_peers: list[str] = []
        for msg in obs.inbox_messages:
            state.last_any_rx_tick = tick
            state.record_comm(
                CommHistoryEntry(
                    tick=tick,
                    direction="rx",
                    peer_id=msg.sender_id,
                    msg_type=msg.msg_type.value,
                    seq_num=msg.seq_num,
                    latency=msg.latency,
                )
            )
            nbr = state.neighbors.get(msg.sender_id)
            if nbr is None:
                nbr = NeighborRecord(peer_id=msg.sender_id)
                state.neighbors[msg.sender_id] = nbr
            nbr.last_heard_tick = tick
            nbr.messages_received += 1

            if msg.msg_type == MessageType.HEARTBEAT:
                hb_seq = int(msg.payload.get("hb_seq", msg.seq_num))
                pos_raw = msg.payload.get("position")
                if isinstance(pos_raw, (list, tuple)) and len(pos_raw) == 2:
                    nbr.last_position = (float(pos_raw[0]), float(pos_raw[1]))
                nbr.last_heartbeat_seq = hb_seq
                nbr.last_operational_state = str(msg.payload.get("operational_state", ""))
                nbr.last_active_task_id = msg.payload.get("active_task_id")
                nbr.last_active_task_progress = float(msg.payload.get("active_task_progress", 0.0))
                loss_est = msg.payload.get("estimated_loss_rate")
                nbr.last_estimated_loss_rate = float(loss_est) if loss_est is not None else None
                obs_peers = frozenset(str(p) for p in msg.payload.get("observed_peers", []))
                nbr.observed_peers = obs_peers
                state.last_heartbeat_timestamps[msg.sender_id] = tick
                raw_liveness = msg.payload.get("peer_liveness")
                peer_liveness: dict[str, int] | None = None
                if isinstance(raw_liveness, dict):
                    peer_liveness = {str(k): int(v) for k, v in raw_liveness.items()}

                hb_transitions = self.failure_monitor.record_heartbeat(
                    msg.sender_id,
                    seq_num=hb_seq,
                    sent_tick=msg.send_time,
                    received_tick=tick,
                    observed_peers=obs_peers,
                    peer_liveness=peer_liveness,
                )
                hb_stats = self.failure_monitor.heartbeats.get(msg.sender_id)
                if hb_stats is not None:
                    nbr.estimated_packet_loss = hb_stats.estimated_loss_rate

                for pid, old_s, new_s in hb_transitions:
                    emitted.append(
                        (
                            "SUSPICION_CHANGED",
                            pid,
                            {"observer": self.robot_id, "old": old_s, "new": new_s, "reason": "heartbeat"},
                        )
                    )
                    if new_s == SuspicionState.RECOVERED.value:
                        reconnected_peers.append(pid)

            elif msg.msg_type == MessageType.FAILURE_VOTE:
                self.failure_monitor.record_vote(msg, tick)

            elif msg.msg_type == MessageType.CBBA_CONSENSUS or msg.msg_type == MessageType.GREEDY_CLAIM:
                active_obj = state.local_tasks.get(state.active_task_id) if state.active_task_id else None
                cur_lock = (
                    state.active_task_id
                    if (
                        active_obj is not None
                        and active_obj.state == TaskState.IN_PROGRESS
                        and active_obj.owner_id == self.robot_id
                    )
                    else None
                )
                prev_owners = self.allocator.get_owner_beliefs()
                prev_epochs = self.allocator.get_task_epochs()
                prev_active = state.active_task_id
                self.allocator.set_active_lock(cur_lock)
                self.allocator.handle_message(msg, tick)
                new_owners = self.allocator.get_owner_beliefs()
                new_epochs = self.allocator.get_task_epochs()
                for tid in sorted(new_owners):
                    if (
                        prev_owners.get(tid) == self.robot_id
                        and new_owners.get(tid) != self.robot_id
                        and new_epochs.get(tid, 0) > prev_epochs.get(tid, 0)
                    ):
                        state.stale_yields += 1
                        emitted.append(
                            (
                                "STALE_ASSIGNMENT_YIELDED",
                                tid,
                                {
                                    "robot_id": self.robot_id,
                                    "winner": new_owners.get(tid),
                                    "epoch": new_epochs.get(tid, 0),
                                    "cause": "allocator_higher_epoch",
                                    "was_active": tid == prev_active,
                                },
                            )
                        )
                self._sync_local_tasks_from_allocator(state, tick, emitted=emitted)

            elif msg.msg_type == MessageType.TASK_COMPLETED:
                tid = str(msg.payload["task_id"])
                by = str(msg.payload.get("completed_by", msg.sender_id))
                at = int(msg.payload.get("completed_at", msg.send_time))
                self._mark_task_completed_local(state, tid, by, at)

            elif msg.msg_type == MessageType.TASK_UPDATE:
                self._handle_task_update(state, msg, tick, emitted)

            elif msg.msg_type == MessageType.LEASE_RENEW:
                tid = str(msg.payload["task_id"])
                epoch = int(msg.payload.get("epoch", 0))
                lt = state.local_tasks.get(tid)
                if lt is not None and not lt.is_terminal:
                    effective_epoch = max(lt.epoch, self.allocator.get_task_epochs().get(tid, 0))
                    if epoch < effective_epoch:
                        continue
                    # Measure lease duration from issuance time (msg.send_time), never arrival tick,
                    # so delayed or pre-crash renewals cannot extend or resurrect expired leases.
                    issue_tick = min(msg.send_time, tick)
                    if (
                        self.leases.enabled
                        and tick > issue_tick + self.leases.lease_duration + self.leases.grace_period
                    ):
                        continue
                    if epoch > effective_epoch:
                        prev_owner = lt.owner_id
                        was_active = state.active_task_id == tid
                        lt.assign(msg.sender_id, tick, epoch=epoch)
                        self.leases.grant_or_renew(tid, msg.sender_id, epoch, issue_tick)
                        self.allocator.force_yield_task(tid, msg.sender_id, epoch, tick)
                        self.assignments.set_owner(tid, msg.sender_id, tick, epoch=epoch)
                        if prev_owner == self.robot_id and msg.sender_id != self.robot_id:
                            state.stale_yields += 1
                            if state.active_task_id == tid:
                                state.active_task_id = None
                                self.allocator.set_active_lock(None)
                            emitted.append(
                                (
                                    "STALE_ASSIGNMENT_YIELDED",
                                    tid,
                                    {
                                        "robot_id": self.robot_id,
                                        "winner": msg.sender_id,
                                        "epoch": epoch,
                                        "cause": "lease_renew_higher_epoch",
                                        "was_active": was_active,
                                    },
                                )
                            )
                    elif lt.owner_id in {None, msg.sender_id}:
                        if self.leases.is_expired(tid, tick):
                            continue
                        self.leases.grant_or_renew(tid, msg.sender_id, epoch, issue_tick)
                        if lt.owner_id is None:
                            lt.assign(msg.sender_id, tick, epoch=epoch)
                            self.allocator.force_yield_task(tid, msg.sender_id, epoch, tick)
                        self.assignments.set_owner(tid, msg.sender_id, tick, epoch=epoch)

            elif msg.msg_type == MessageType.HANDOFF_REQUEST:
                ack = self._handle_handoff_request(state, battery, msg, tick)
                if ack is not None:
                    outgoing.append(ack)

            elif msg.msg_type == MessageType.HANDOFF_ACK:
                consumed = self.handoff.consume_ack(msg)
                if consumed is not None:
                    tid, accepted, epoch, _ = consumed
                    if accepted:
                        lt = state.local_tasks.get(tid)
                        effective_epoch = (
                            max(lt.epoch, self.allocator.get_task_epochs().get(tid, 0))
                            if lt is not None
                            else epoch
                        )
                        # Ignore delayed/stale ACKs if task completed, epoch moved on, or self no longer owns it.
                        if lt is None or lt.is_terminal or effective_epoch != epoch or lt.owner_id != self.robot_id:
                            continue
                        state.handoffs_sent += 1
                        new_epoch = epoch + 1
                        self.allocator.force_yield_task(tid, msg.sender_id, new_epoch, tick)
                        lt.assign(msg.sender_id, tick, epoch=new_epoch)
                        self.leases.grant_or_renew(tid, msg.sender_id, new_epoch, tick)
                        self.assignments.set_owner(tid, msg.sender_id, tick, epoch=new_epoch)
                        if state.active_task_id == tid:
                            state.active_task_id = None
                            self.allocator.set_active_lock(None)
                        emitted.append(
                            (
                                "HANDOFF_COMPLETED",
                                tid,
                                {"from": self.robot_id, "to": msg.sender_id, "epoch": new_epoch},
                            )
                        )

            elif msg.msg_type in {MessageType.RECONCILE_SYNC, MessageType.RECONCILE_ACK}:
                # Sync accepted allocator epochs into local_tasks before conflict resolution.
                self._sync_local_tasks_from_allocator(state, tick, emitted=emitted)
                outcomes = self.reconciler.reconcile_payload(state.local_tasks, msg)
                for oc in outcomes:
                    self._apply_reconciliation(state, oc, msg.sender_id, tick, emitted)
                if msg.msg_type == MessageType.RECONCILE_SYNC and self.config.recovery.reconciliation_enabled:
                    outgoing.append(
                        self.reconciler.build_sync_message(
                            sender_id=self.robot_id,
                            receiver_id=msg.sender_id,
                            tasks=state.local_tasks,
                            tick=tick,
                            seq_num=state.allocate_msg_seq(),
                            is_ack=True,
                        )
                    )

        # 2. Failure detection & consensus verification evaluation
        fd_transitions, vote_msgs = self.failure_monitor.evaluate_all(tick, state)
        outgoing.extend(vote_msgs)
        for pid, old_s, new_s in fd_transitions:
            emitted.append(
                (
                    "SUSPICION_CHANGED",
                    pid,
                    {
                        "observer": self.robot_id,
                        "old": old_s,
                        "new": new_s,
                        "reason": self.failure_monitor.assessments[pid].reason,
                    },
                )
            )
            if new_s == SuspicionState.RECOVERED.value:
                reconnected_peers.append(pid)

        state.suspicion_map = dict(self.failure_monitor.assessments)

        # Update own perceived isolation status strictly from local observations!
        self_isolated = self.failure_monitor.is_self_isolated(tick)
        if self_isolated and not self._was_isolated:
            self._was_isolated = True
            state.transition_state(OperationalState.COMMUNICATION_ISOLATED)
            emitted.append(
                ("ROBOT_STATE_CHANGED", self.robot_id, {"state": OperationalState.COMMUNICATION_ISOLATED.value})
            )
        elif not self_isolated and self._was_isolated:
            self._was_isolated = False
            state.reconnected_since_tick = tick
            self._recovering_tick = tick
            state.transition_state(OperationalState.RECOVERING)
            emitted.append(
                ("ROBOT_STATE_CHANGED", self.robot_id, {"state": OperationalState.RECOVERING.value})
            )
            if self.config.recovery.reconcile_on_reconnect and self.config.recovery.reconciliation_enabled:
                outgoing.append(
                    self.reconciler.build_sync_message(
                        sender_id=self.robot_id,
                        receiver_id=None,
                        tasks=state.local_tasks,
                        tick=tick,
                        seq_num=state.allocate_msg_seq(),
                    )
                )

        # Trigger targeted reconciliation with any peer that just recovered
        if (
            self.config.recovery.reconciliation_enabled
            and self.config.recovery.reconcile_on_reconnect
            and reconnected_peers
        ):
            for peer_id in sorted(set(reconnected_peers)):
                outgoing.append(
                    self.reconciler.build_sync_message(
                        sender_id=self.robot_id,
                        receiver_id=peer_id,
                        tasks=state.local_tasks,
                        tick=tick,
                        seq_num=state.allocate_msg_seq(),
                    )
                )

        # Periodic reconciliation broadcast (helps heal split-brain after partitions)
        if (
            self.config.recovery.reconciliation_enabled
            and not self_isolated
            and tick > 0
            and tick - self._last_reconcile_tx >= self.config.recovery.reconcile_interval
        ):
            outgoing.append(
                self.reconciler.build_sync_message(
                    sender_id=self.robot_id,
                    receiver_id=None,
                    tasks=state.local_tasks,
                    tick=tick,
                    seq_num=state.allocate_msg_seq(),
                )
            )
            self._last_reconcile_tx = tick

        # 3. Recovery: check if any peer-owned task should be released under reallocation policy
        if not self_isolated:
            self._check_peer_task_reallocation(state, tick, outgoing, emitted)
        self.handoff.expire_timed_out(tick)

        # Optional graceful handoff when battery drops below threshold
        if (
            self.config.recovery.handoff_enabled
            and battery.fraction <= self.config.recovery.handoff_battery_threshold
            and state.active_task_id is not None
            and state.active_task_id not in self.handoff.pending
        ):
            ho_msg = self._maybe_request_handoff(state, tick)
            if ho_msg is not None:
                outgoing.append(ho_msg)
                emitted.append(
                    ("HANDOFF_REQUESTED", state.active_task_id, {"from": self.robot_id, "to": ho_msg.receiver_id})
                )

        # 4. Decentralized task allocation step
        active_task_obj = state.local_tasks.get(state.active_task_id) if state.active_task_id else None
        locked_active = (
            state.active_task_id
            if (active_task_obj is not None and active_task_obj.state == TaskState.IN_PROGRESS)
            else None
        )
        assigned_ids, coord_msgs = self.allocator.step(
            tick=tick,
            robot_pos=state.position,
            robot_caps=state.capabilities,
            speed=state.speed,
            work_rate=state.work_rate,
            battery=battery,
            known_tasks=state.local_tasks,
            active_task_id=locked_active,
            completed_task_ids=self._completed_local,
            seq_allocator=state,
        )
        outgoing.extend(coord_msgs)
        state.assigned_tasks = list(assigned_ids)
        self._sync_local_tasks_from_allocator(state, tick, emitted=emitted)

        # Maintain active target & lease renewal
        if assigned_ids:
            next_tid = assigned_ids[0]
            if state.active_task_id != next_tid:
                state.active_task_id = next_tid
            lt = state.local_tasks.get(next_tid)
            if lt is not None and not lt.is_terminal:
                if lt.owner_id != self.robot_id:
                    lt.assign(self.robot_id, tick, epoch=lt.epoch)
                self.assignments.set_owner(next_tid, self.robot_id, tick, epoch=lt.epoch)
                if self.leases.enabled and self.leases.needs_renewal(next_tid, self.robot_id, tick):
                    self.leases.grant_or_renew(next_tid, self.robot_id, lt.epoch, tick)
                    seq = state.allocate_msg_seq()
                    outgoing.append(
                        Message(
                            msg_id=f"{self.robot_id}:lr:{seq}",
                            sender_id=self.robot_id,
                            receiver_id=None,
                            msg_type=MessageType.LEASE_RENEW,
                            payload={"task_id": next_tid, "epoch": lt.epoch},
                            send_time=tick,
                            seq_num=seq,
                            epoch=lt.epoch,
                        )
                    )
        else:
            state.active_task_id = None

        # 5. Movement & local task execution intent
        desired_goal = None
        max_move = 0.0
        work_tid: str | None = None
        work_units = 0.0
        completed_tid: str | None = None

        if state.active_task_id is not None:
            task = state.local_tasks.get(state.active_task_id)
            if task is not None and not task.is_terminal:
                dist = euclidean_distance(state.position, task.position)
                eff = capability_efficiency(
                    state.capabilities,
                    task.required_capabilities,
                    self.config.coordination.cost.specialist_bonus,
                )
                if dist <= state.task_reach_radius and eff > 0.0:
                    work_tid = task.task_id
                    remaining_cost = max(0.0, task.execution_cost - task.progress)
                    work_units = min(state.work_rate * eff * obs.dt, remaining_cost)
                    done = task.advance(work_units, self.robot_id, tick)
                    state.local_task_work[task.task_id] = task.progress
                    if not done and task.state == TaskState.IN_PROGRESS:
                        self.allocator.set_active_lock(task.task_id)
                    if done:
                        completed_tid = task.task_id
                        self._mark_task_completed_local(state, task.task_id, self.robot_id, tick)
                        self._sync_local_tasks_from_allocator(state, tick, emitted=emitted)
                        seq = state.allocate_msg_seq()
                        outgoing.append(
                            Message(
                                msg_id=f"{self.robot_id}:tc:{seq}",
                                sender_id=self.robot_id,
                                receiver_id=None,
                                msg_type=MessageType.TASK_COMPLETED,
                                payload={
                                    "task_id": task.task_id,
                                    "completed_by": self.robot_id,
                                    "completed_at": tick,
                                    "epoch": task.epoch,
                                },
                                send_time=tick,
                                seq_num=seq,
                                epoch=task.epoch,
                            )
                        )
                else:
                    desired_goal = task.position
                    max_move = state.speed * obs.dt * (0.6 if battery.is_low else 1.0)

        # Update operational state from local status (without overriding COMMUNICATION_ISOLATED)
        if not self_isolated:
            if state.operational_state == OperationalState.RECOVERING and self._recovering_tick is None:
                self._recovering_tick = tick
            elif self._recovering_tick == tick:
                pass
            else:
                self._recovering_tick = None
                if battery.is_low:
                    state.transition_state(OperationalState.DEGRADED)
                elif state.active_task_id is not None:
                    state.transition_state(OperationalState.ACTIVE)
                else:
                    state.transition_state(OperationalState.IDLE)

        # 6. Periodic heartbeat emission
        if tick - self._last_heartbeat_tx >= self.config.failure_detection.heartbeat_interval:
            hb_seq = state.allocate_heartbeat_seq()
            msg_seq = state.allocate_msg_seq()
            active_prog = 0.0
            if state.active_task_id and state.active_task_id in state.local_tasks:
                active_prog = state.local_tasks[state.active_task_id].progress_fraction
            observed = sorted(
                pid
                for pid, a in self.failure_monitor.assessments.items()
                if a.last_heard_tick is not None
                and tick - a.last_heard_tick <= self.config.failure_detection.heartbeat_interval * 3
            )
            hb_payload: dict[str, object] = {
                "hb_seq": hb_seq,
                "position": [round(state.position[0], 3), round(state.position[1], 3)],
                "operational_state": state.operational_state.value,
                "active_task_id": state.active_task_id,
                "active_task_progress": round(active_prog, 3),
                "observed_peers": observed,
                "estimated_loss_rate": self.failure_monitor.heartbeats.mean_observed_loss(),
            }
            hb_size_bytes: int | None = None
            if self.config.failure_detection.indirect_liveness_mode == "liveness_gossip":
                liveness_map = self.failure_monitor.export_liveness_map(tick)
                hb_payload["peer_liveness"] = liveness_map
                hb_size_bytes = DEFAULT_MESSAGE_BYTES[MessageType.HEARTBEAT] + 12 * len(liveness_map)
            outgoing.append(
                Message(
                    msg_id=f"{self.robot_id}:hb:{hb_seq}",
                    sender_id=self.robot_id,
                    receiver_id=None,
                    msg_type=MessageType.HEARTBEAT,
                    payload=hb_payload,
                    send_time=tick,
                    seq_num=msg_seq,
                    size_bytes=hb_size_bytes,
                )
            )
            self._last_heartbeat_tx = tick

        for msg in outgoing:
            state.record_comm(
                CommHistoryEntry(
                    tick=tick,
                    direction="tx",
                    peer_id=msg.receiver_id or "*",
                    msg_type=msg.msg_type.value,
                    seq_num=msg.seq_num,
                )
            )

        return RobotAction(
            robot_id=self.robot_id,
            desired_goal=desired_goal,
            max_move_distance=max_move,
            work_task_id=work_tid,
            work_units=work_units,
            completed_task_id=completed_tid,
            outgoing_messages=tuple(outgoing),
            emitted_events=tuple(emitted),
        )

    def _sync_local_tasks_from_allocator(
        self,
        state: RobotInternalState,
        tick: int,
        *,
        emitted: list[tuple[str, str | None, dict[str, object]]] | None = None,
    ) -> None:
        # Propagate monotonic completion tombstones learned through allocator gossip
        # (protects EXPIRED tasks from flipping to COMPLETED and preserves earliest completer).
        for tid, (by, at) in self.allocator.get_completed_tasks().items():
            if not by:
                continue
            lt = state.local_tasks.get(tid)
            if lt is None or lt.state == TaskState.EXPIRED:
                continue
            existing_at = lt.completed_at if lt.completed_at is not None else 10**9
            existing_by = lt.completed_by or ""
            if lt.state != TaskState.COMPLETED or (at, by) < (existing_at, existing_by):
                self._mark_task_completed_local(state, tid, by, at)

        beliefs = self.allocator.get_owner_beliefs()
        epoch_map = self.allocator.get_task_epochs()
        completed_map = self.allocator.get_completed_tasks()
        for tid, owner in beliefs.items():
            lt = state.local_tasks.get(tid)
            if lt is None or lt.is_terminal or tid in completed_map:
                continue
            alloc_epoch = epoch_map.get(tid, lt.epoch)
            # Detect handoff whose consensus announcement beat HANDOFF_ACK so requester cannot re-steal
            ph = self.handoff.pending.get(tid)
            if ph is not None and owner == ph.target_id and alloc_epoch >= ph.epoch + 1:
                self.handoff.pending.pop(tid, None)
                state.handoffs_sent += 1
                if state.active_task_id == tid:
                    state.active_task_id = None
                    self.allocator.set_active_lock(None)
                if emitted is not None:
                    emitted.append(
                        (
                            "HANDOFF_COMPLETED",
                            tid,
                            {"from": self.robot_id, "to": ph.target_id, "epoch": alloc_epoch},
                        )
                    )
            epoch_advanced = alloc_epoch > lt.epoch
            if epoch_advanced:
                lt.epoch = alloc_epoch
            existing_lease = self.leases.leases.get(tid)
            lease_stale = existing_lease is not None and existing_lease.epoch < lt.epoch
            am_rec = self.assignments.records.get(tid)
            am_stale = am_rec is not None and am_rec.epoch < lt.epoch
            if owner is None:
                if lt.owner_id is not None and lt.state != TaskState.UNASSIGNED:
                    lt.release(bump_epoch=False)
                self.leases.remove(tid)
                self.assignments.set_owner(tid, None, tick, epoch=lt.epoch)
            elif lt.owner_id != owner:
                lt.assign(owner, tick, epoch=lt.epoch)
                self.assignments.set_owner(tid, owner, tick, epoch=lt.epoch)
                self.leases.grant_or_renew(tid, owner, lt.epoch, tick)
            elif epoch_advanced or lease_stale or am_stale:
                self.assignments.set_owner(tid, owner, tick, epoch=lt.epoch)
                if epoch_advanced or lease_stale:
                    self.leases.grant_or_renew(tid, owner, lt.epoch, tick)

    def _mark_task_completed_local(
        self, state: RobotInternalState, task_id: str, completed_by: str, completed_at: int
    ) -> None:
        self._completed_local.add(task_id)
        lt = state.local_tasks.get(task_id)
        if lt is not None and lt.state == TaskState.COMPLETED:
            existing_at = lt.completed_at if lt.completed_at is not None else 10**9
            existing_by = lt.completed_by or ""
            claim = (completed_by, completed_at)
            if claim not in lt.completion_claims:
                lt.completion_claims.append(claim)
            if (completed_at, completed_by) > (existing_at, existing_by):
                self.leases.remove(task_id)
                if state.active_task_id == task_id:
                    state.active_task_id = None
                return
            lt.owner_id = completed_by
            lt.completed_by = completed_by
            lt.completed_at = completed_at
        elif lt is not None and not lt.is_terminal:
            if lt.state == TaskState.BLOCKED:
                lt.release(bump_epoch=False)
            if lt.owner_id != completed_by or lt.state == TaskState.UNASSIGNED:
                lt.assign(completed_by, completed_at, epoch=lt.epoch)
            if lt.state == TaskState.ASSIGNED:
                lt.start(completed_by, completed_at)
            lt.complete(completed_by, completed_at)
        self.leases.remove(task_id)
        self.allocator.notify_task_completed(task_id, completed_by, completed_at)
        if lt is None or lt.state == TaskState.COMPLETED:
            self.assignments.set_owner(
                task_id,
                completed_by,
                completed_at,
                epoch=lt.epoch if lt is not None else None,
                state=TaskState.COMPLETED.value,
            )
        if completed_by == self.robot_id and task_id not in state.completed_tasks:
            state.completed_tasks.append(task_id)
        if state.active_task_id == task_id:
            state.active_task_id = None

    def _handle_task_update(
        self,
        state: RobotInternalState,
        msg: Message,
        tick: int,
        emitted: list[tuple[str, str | None, dict[str, object]]],
    ) -> None:
        tid = str(msg.payload["task_id"])
        lt = state.local_tasks.get(tid)
        if lt is None or lt.is_terminal:
            return
        action = str(msg.payload.get("action", ""))
        incoming_epoch = int(msg.payload.get("epoch", 0))
        effective_epoch = max(lt.epoch, self.allocator.get_task_epochs().get(tid, 0))
        # Only strictly newer releases advance epoch and clear ownership; duplicate,
        # stale, and post-reassignment releases (incoming_epoch <= effective_epoch) are no-ops.
        if action == "release" and incoming_epoch > effective_epoch:
            if lt.state != TaskState.UNASSIGNED:
                lt.release(bump_epoch=False)
            lt.epoch = incoming_epoch
            self.leases.remove(tid)
            self.allocator.notify_task_released(tid, incoming_epoch, tick)
            self.assignments.set_owner(tid, None, tick, epoch=incoming_epoch)
            if state.active_task_id == tid:
                state.active_task_id = None
                self.allocator.set_active_lock(None)
                state.stale_yields += 1
                emitted.append(
                    (
                        "STALE_ASSIGNMENT_YIELDED",
                        tid,
                        {
                            "robot_id": self.robot_id,
                            "new_epoch": incoming_epoch,
                            "cause": "task_update_release",
                            "was_active": True,
                        },
                    )
                )

    def _handle_handoff_request(
        self,
        state: RobotInternalState,
        battery: BatteryModel,
        msg: Message,
        tick: int,
    ) -> Message | None:
        tid = str(msg.payload["task_id"])
        epoch = int(msg.payload.get("epoch", 0))
        progress = float(msg.payload.get("progress", 0.0))
        lt = state.local_tasks.get(tid)
        effective_epoch = (
            max(lt.epoch, self.allocator.get_task_epochs().get(tid, 0))
            if lt is not None
            else epoch
        )
        # Idempotent duplicate HANDOFF_REQUEST already accepted by this robot.
        if (
            lt is not None
            and not lt.is_terminal
            and self._accepted_handoffs.get(tid) == (msg.sender_id, epoch)
            and lt.owner_id == self.robot_id
            and effective_epoch == epoch + 1
        ):
            return self.handoff.create_ack(
                sender_id=self.robot_id,
                requester_id=msg.sender_id,
                task_id=tid,
                epoch=epoch,
                accepted=True,
                tick=tick,
                seq_num=state.allocate_msg_seq(),
            )
        bat_ok = True
        if lt is not None and self.config.coordination.cost.enforce_battery_constraint:
            est_rem = max(0.0, lt.execution_cost - max(lt.progress, progress))
            est_energy = battery.estimate_task_cost(
                euclidean_distance(state.position, lt.position), est_rem
            )
            bat_ok = battery.can_afford(
                est_energy,
                reserve_fraction=self.config.coordination.cost.battery_reserve_fraction,
            )
        can_take = (
            lt is not None
            and not lt.is_terminal
            and not battery.is_low
            and bat_ok
            and state.active_task_id is None
            and has_required_capabilities(state.capabilities, lt.required_capabilities)
            and epoch >= effective_epoch
            and (epoch > effective_epoch or lt.owner_id in {None, msg.sender_id})
        )
        if can_take and lt is not None:
            new_epoch = max(effective_epoch, epoch) + 1
            lt.progress = max(lt.progress, progress)
            lt.assign(self.robot_id, tick, epoch=new_epoch)
            self.allocator.force_yield_task(tid, self.robot_id, new_epoch, tick)
            self.leases.grant_or_renew(tid, self.robot_id, new_epoch, tick)
            self.assignments.set_owner(tid, self.robot_id, tick, epoch=new_epoch)
            state.active_task_id = tid
            state.handoffs_received += 1
            self._accepted_handoffs[tid] = (msg.sender_id, epoch)
        return self.handoff.create_ack(
            sender_id=self.robot_id,
            requester_id=msg.sender_id,
            task_id=tid,
            epoch=epoch,
            accepted=can_take,
            tick=tick,
            seq_num=state.allocate_msg_seq(),
        )

    def _maybe_request_handoff(self, state: RobotInternalState, tick: int) -> Message | None:
        tid = state.active_task_id
        if tid is None:
            return None
        lt = state.local_tasks.get(tid)
        if lt is None or lt.is_terminal:
            return None
        # Choose closest healthy peer heard recently
        best_peer: str | None = None
        best_dist = float("inf")
        for pid, nbr in state.neighbors.items():
            if self.failure_monitor.get_state(pid) != SuspicionState.HEALTHY:
                continue
            if nbr.last_position is None or nbr.last_heard_tick is None:
                continue
            if tick - nbr.last_heard_tick > self.config.failure_detection.suspect_timeout:
                continue
            d = euclidean_distance(nbr.last_position, lt.position)
            if d < best_dist:
                best_dist = d
                best_peer = pid
        if best_peer is None:
            return None
        return self.handoff.create_request(
            sender_id=self.robot_id,
            target_id=best_peer,
            task_id=tid,
            epoch=lt.epoch,
            progress=lt.progress,
            tick=tick,
            seq_num=state.allocate_msg_seq(),
        )

    def _check_peer_task_reallocation(
        self,
        state: RobotInternalState,
        tick: int,
        outgoing: list[Message],
        emitted: list[tuple[str, str | None, dict[str, object]]],
    ) -> None:
        beliefs = self.allocator.get_owner_beliefs()
        fd_cfg = self.config.failure_detection
        use_indirect = fd_cfg.indirect_liveness_mode != "none"
        reachable_set = set(self.failure_monitor._reachable_peers(tick)) if use_indirect else set()
        for tid in sorted(beliefs):
            owner = beliefs[tid]
            if owner is None or owner == self.robot_id:
                continue
            lt = state.local_tasks.get(tid)
            if lt is None or lt.is_terminal:
                continue
            if use_indirect and self.failure_monitor.is_indirectly_alive(owner, tick, reachable_set):
                continue
            owner_state = self.failure_monitor.get_state(owner)
            decision = self.realloc.should_reallocate(
                task_id=tid,
                owner_state=owner_state,
                lease_manager=self.leases,
                current_tick=tick,
                task_deadline=lt.deadline,
            )
            if decision.should_release:
                new_epoch = max(lt.epoch, self.allocator.get_task_epochs().get(tid, 0)) + 1
                if lt.state != TaskState.UNASSIGNED:
                    lt.release(bump_epoch=False)
                lt.epoch = new_epoch
                self.leases.remove(tid)
                self.allocator.notify_task_released(tid, new_epoch, tick)
                self.assignments.set_owner(tid, None, tick, epoch=new_epoch)
                if decision.reason == "lease_expired":
                    emitted.append(
                        (
                            "LEASE_EXPIRED",
                            tid,
                            {"prev_owner": owner, "by": self.robot_id, "old_epoch": new_epoch - 1},
                        )
                    )
                emitted.append(
                    (
                        "TASK_RELEASED",
                        tid,
                        {"prev_owner": owner, "new_epoch": new_epoch, "reason": decision.reason},
                    )
                )
                seq = state.allocate_msg_seq()
                outgoing.append(
                    Message(
                        msg_id=f"{self.robot_id}:rel:{seq}",
                        sender_id=self.robot_id,
                        receiver_id=None,
                        msg_type=MessageType.TASK_UPDATE,
                        payload={"task_id": tid, "action": "release", "epoch": new_epoch, "reason": decision.reason},
                        send_time=tick,
                        seq_num=seq,
                        epoch=new_epoch,
                    )
                )

    def _apply_reconciliation(
        self,
        state: RobotInternalState,
        outcome: object,
        sender_id: str,
        tick: int,
        emitted: list[tuple[str, str | None, dict[str, object]]],
    ) -> None:
        from resilient.recovery.reconciliation import ReconciliationOutcome

        assert isinstance(outcome, ReconciliationOutcome)
        tid = outcome.task_id
        lt = state.local_tasks.get(tid)
        if lt is None:
            return

        if outcome.action == "conflict_both_completed":
            emitted.append(
                (
                    "RECONCILIATION_EVENT",
                    tid,
                    {
                        "action": outcome.action,
                        "canonical": outcome.completed_by,
                        "peer": sender_id,
                        "robot_id": self.robot_id,
                    },
                )
            )
            if outcome.completed_by is not None:
                self._mark_task_completed_local(
                    state,
                    tid,
                    outcome.completed_by,
                    outcome.completed_at if outcome.completed_at is not None else tick,
                )
        elif outcome.action == "record_completed":
            self._mark_task_completed_local(
                state,
                tid,
                outcome.completed_by or sender_id,
                outcome.completed_at if outcome.completed_at is not None else tick,
            )
            emitted.append(
                (
                    "RECONCILIATION_EVENT",
                    tid,
                    {"action": "record_completed", "by": outcome.completed_by, "robot_id": self.robot_id},
                )
            )
        elif outcome.action in {"adopt_remote", "yield_stale"}:
            prev_owner = lt.owner_id
            was_active = state.active_task_id == tid
            if outcome.winning_state == TaskState.EXPIRED.value:
                if not lt.is_terminal:
                    lt.expire()
                self.leases.remove(tid)
                if was_active:
                    state.active_task_id = None
                    self.allocator.set_active_lock(None)
                if lt.state == TaskState.EXPIRED:
                    exp_epoch = max(lt.epoch, outcome.winning_epoch)
                    self.allocator.force_yield_task(tid, None, exp_epoch, tick)
                    self.assignments.set_owner(
                        tid, None, tick, epoch=exp_epoch, state=TaskState.EXPIRED.value
                    )
                return
            if lt.is_terminal:
                return
            effective_epoch = max(lt.epoch, self.allocator.get_task_epochs().get(tid, 0))
            if outcome.winning_epoch < effective_epoch:
                return
            higher_epoch = outcome.winning_epoch > effective_epoch
            lt.epoch = max(effective_epoch, outcome.winning_epoch)
            emitted.append(
                (
                    "RECONCILIATION_EVENT",
                    tid,
                    {
                        "action": outcome.action,
                        "winner": outcome.winning_owner,
                        "epoch": lt.epoch,
                        "robot_id": self.robot_id,
                    },
                )
            )
            if outcome.winning_owner is None:
                if lt.state != TaskState.UNASSIGNED:
                    lt.release(bump_epoch=False)
                self.leases.remove(tid)
                self.allocator.notify_task_released(tid, lt.epoch, tick)
                if prev_owner == self.robot_id:
                    state.stale_yields += 1
                    if was_active:
                        state.active_task_id = None
                        self.allocator.set_active_lock(None)
                    emitted.append(
                        (
                            "STALE_ASSIGNMENT_YIELDED",
                            tid,
                            {
                                "robot_id": self.robot_id,
                                "winner": None,
                                "epoch": lt.epoch,
                                "cause": "reconcile_release",
                                "was_active": was_active,
                            },
                        )
                    )
            else:
                same_owner = outcome.winning_owner == prev_owner
                if same_owner and lt.state in {TaskState.ASSIGNED, TaskState.IN_PROGRESS}:
                    # Preserve ongoing execution state and original assigned_at on same-owner reconciliation.
                    lt.progress = min(lt.execution_cost, max(lt.progress, outcome.winning_progress))
                    self.allocator.force_yield_task(tid, outcome.winning_owner, lt.epoch, tick)
                    existing_lease = self.leases.leases.get(tid)
                    if (
                        existing_lease is None
                        or existing_lease.holder_id != outcome.winning_owner
                        or existing_lease.epoch < lt.epoch
                    ):
                        self.leases.grant_or_renew(tid, outcome.winning_owner, lt.epoch, tick)
                else:
                    lt.assign(outcome.winning_owner, tick, epoch=lt.epoch)
                    lt.progress = min(
                        lt.execution_cost,
                        max(lt.progress, outcome.winning_progress) if same_owner else outcome.winning_progress,
                    )
                    self.allocator.force_yield_task(tid, outcome.winning_owner, lt.epoch, tick)
                    self.leases.grant_or_renew(tid, outcome.winning_owner, lt.epoch, tick)
            if outcome.winning_owner is not None and outcome.winning_owner == prev_owner and tid in self.assignments.records:
                rec = self.assignments.records[tid]
                rec.epoch = max(rec.epoch, lt.epoch)
                rec.progress = lt.progress
                rec.state = lt.state.value
            else:
                self.assignments.set_owner(
                    tid,
                    outcome.winning_owner,
                    tick,
                    epoch=lt.epoch,
                    progress=lt.progress,
                    state=lt.state.value,
                )
            if outcome.action == "yield_stale" and prev_owner == self.robot_id and outcome.winning_owner is not None:
                state.stale_yields += 1
                if state.active_task_id == tid:
                    state.active_task_id = None
                    self.allocator.set_active_lock(None)
                emitted.append(
                    (
                        "STALE_ASSIGNMENT_YIELDED",
                        tid,
                        {
                            "robot_id": self.robot_id,
                            "winner": outcome.winning_owner,
                            "epoch": lt.epoch,
                            "cause": "reconcile_higher_epoch" if higher_epoch else "reconcile_same_epoch",
                            "was_active": was_active,
                        },
                    )
                )

