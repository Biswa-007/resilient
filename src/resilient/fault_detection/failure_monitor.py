"""Per-agent failure monitor combining heartbeat tracking, detectors, consensus votes, and classifier."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol

from resilient.communication.message import Message, MessageType
from resilient.core.configuration import FailureDetectionConfig, FailureDetectorType
from resilient.fault_detection.adaptive_timeout import AdaptiveEWMADetector, PhiAccrualDetector
from resilient.fault_detection.failure_classifier import (
    EvidenceBasedFailureClassifier,
    FailureClassifier,
    FailureEvidence,
)
from resilient.fault_detection.heartbeat import HeartbeatTracker
from resilient.fault_detection.suspicion_state import PeerAssessment, SuspicionState
from resilient.fault_detection.timeout import (
    FixedTimeoutDetector,
    ImmediateTimeoutDetector,
    LocalFailureDetector,
)


class _SeqAllocator(Protocol):
    def allocate_msg_seq(self) -> int: ...


@dataclass(slots=True)
class PeerVote:
    voter_id: str
    target_id: str
    state: SuspicionState
    last_heard_target: int | None
    tick: int


def _build_base_detector(cfg: FailureDetectionConfig) -> LocalFailureDetector:
    if cfg.detector == FailureDetectorType.IMMEDIATE:
        return ImmediateTimeoutDetector(
            heartbeat_interval=cfg.heartbeat_interval,
            miss_multiplier=cfg.immediate_miss_multiplier,
        )
    if cfg.detector == FailureDetectorType.FIXED:
        return FixedTimeoutDetector(
            suspect_timeout=cfg.suspect_timeout,
            unreachable_timeout=cfg.unreachable_timeout,
            confirmed_fail_timeout=cfg.confirmed_fail_timeout,
        )
    if cfg.detector == FailureDetectorType.ADAPTIVE_EWMA:
        return AdaptiveEWMADetector(
            heartbeat_interval=cfg.heartbeat_interval,
            margin_k=cfg.adaptive_margin_k,
            min_timeout=cfg.adaptive_min_timeout,
            max_timeout=cfg.adaptive_max_timeout,
        )
    if cfg.detector == FailureDetectorType.PHI_ACCRUAL:
        return PhiAccrualDetector(
            heartbeat_interval=cfg.heartbeat_interval,
            min_samples=cfg.phi_min_samples,
            phi_suspect=cfg.phi_suspect,
            phi_unreachable=cfg.phi_unreachable,
            phi_confirm=cfg.phi_confirm,
            min_std=cfg.phi_min_std,
        )
    if cfg.detector == FailureDetectorType.CONSENSUS:
        if cfg.consensus_base_detector == "fixed":
            return FixedTimeoutDetector(
                suspect_timeout=cfg.suspect_timeout,
                unreachable_timeout=cfg.unreachable_timeout,
                confirmed_fail_timeout=cfg.confirmed_fail_timeout,
            )
        if cfg.consensus_base_detector == "phi_accrual":
            return PhiAccrualDetector(
                heartbeat_interval=cfg.heartbeat_interval,
                min_samples=cfg.phi_min_samples,
                phi_suspect=cfg.phi_suspect,
                phi_unreachable=cfg.phi_unreachable,
                phi_confirm=cfg.phi_confirm,
                min_std=cfg.phi_min_std,
            )
        return AdaptiveEWMADetector(
            heartbeat_interval=cfg.heartbeat_interval,
            margin_k=cfg.adaptive_margin_k,
            min_timeout=cfg.adaptive_min_timeout,
            max_timeout=cfg.adaptive_max_timeout,
        )
    # CLASSIFIER uses FixedTimeoutDetector only as fallback reference; primary logic uses classifier
    return FixedTimeoutDetector(
        suspect_timeout=cfg.suspect_timeout,
        unreachable_timeout=cfg.unreachable_timeout,
        confirmed_fail_timeout=cfg.confirmed_fail_timeout,
    )


class FailureMonitor:
    """Agent-local failure monitoring subsystem."""

    def __init__(
        self,
        robot_id: str,
        config: FailureDetectionConfig,
        known_peers: Iterable[str],
        *,
        classifier: FailureClassifier | None = None,
    ) -> None:
        self.robot_id = robot_id
        self.config = config
        self.heartbeats = HeartbeatTracker(
            heartbeat_interval=config.heartbeat_interval,
            window_size=config.phi_window_size,
            ewma_alpha=config.adaptive_alpha,
            ewma_beta=config.adaptive_beta,
        )
        self.base_detector = _build_base_detector(config)
        self.classifier: FailureClassifier = (
            classifier
            if classifier is not None
            else EvidenceBasedFailureClassifier(
                confirm_threshold=config.classifier_confirm_threshold,
                unreachable_threshold=config.classifier_unreachable_threshold,
            )
        )
        self.assessments: dict[str, PeerAssessment] = {
            pid: PeerAssessment(peer_id=pid) for pid in known_peers if pid != robot_id
        }
        # Peer votes: target_id -> {voter_id -> PeerVote}
        self._votes: dict[str, dict[str, PeerVote]] = {}
        # Indirect reachability heard from neighbors' heartbeat payloads
        # target_id -> {reporter_id -> tick_when_reported}
        self._indirect_alive: dict[str, dict[str, int]] = {}
        self._last_vote_sent: dict[str, tuple[int, SuspicionState]] = {}
        self._recovered_since: dict[str, int] = {}
        self._last_hb_sent_tick: dict[str, int] = {}
        # Monotonic transitive liveness: peer_id -> max origin_send_tick observed
        self._peer_liveness: dict[str, int] = {}
        self._reset_tick: int = 0

    def register_peer(self, peer_id: str) -> None:
        if peer_id != self.robot_id and peer_id not in self.assessments:
            self.assessments[peer_id] = PeerAssessment(peer_id=peer_id)

    def record_heartbeat(
        self,
        peer_id: str,
        *,
        seq_num: int,
        sent_tick: int,
        received_tick: int,
        observed_peers: Iterable[str] = (),
        peer_liveness: Mapping[str, int] | None = None,
    ) -> list[tuple[str, str, str]]:
        """Update tracker on incoming heartbeat and handle recovery transitions."""
        self.register_peer(peer_id)
        self.heartbeats.record_heartbeat(
            peer_id, seq_num=seq_num, sent_tick=sent_tick, received_tick=received_tick
        )
        for p in observed_peers:
            if p != self.robot_id:
                ind_map = self._indirect_alive.setdefault(p, {})
                if sent_tick > ind_map.get(peer_id, -1):
                    ind_map[peer_id] = sent_tick

        # Advance direct subject liveness monotonically using the subject's own send tick.
        if sent_tick <= received_tick and sent_tick > self._peer_liveness.get(peer_id, -1):
            self._peer_liveness[peer_id] = sent_tick

        # Merge transitive liveness ONLY in liveness_gossip mode (monotonic max prevents loops).
        if self.config.indirect_liveness_mode == "liveness_gossip" and peer_liveness:
            for p, origin_tick in peer_liveness.items():
                if p == self.robot_id or origin_tick > received_tick:
                    continue
                if origin_tick > self._peer_liveness.get(p, -1):
                    self.register_peer(p)
                    self._peer_liveness[p] = origin_tick

        prev_sent = self._last_hb_sent_tick.get(peer_id, -1)
        if sent_tick < prev_sent:
            # Stale delayed heartbeat sent prior to a fresher heartbeat: do not trigger spurious recovery
            return []
        self._last_hb_sent_tick[peer_id] = sent_tick

        transitions: list[tuple[str, str, str]] = []
        assessment = self.assessments[peer_id]
        assessment.last_heard_tick = received_tick
        if assessment.state in {
            SuspicionState.UNREACHABLE,
            SuspicionState.CONFIRMED_FAILED,
        }:
            if sent_tick < assessment.last_transition_tick and assessment.state == SuspicionState.CONFIRMED_FAILED:
                # Packet was transmitted before failure declaration (delayed pre-crash frame)
                return []
            prev = assessment.state.value
            if assessment.transition(
                SuspicionState.RECOVERED,
                received_tick,
                confidence=0.9,
                uncertainty=0.1,
                reason="heartbeat_restored",
            ):
                self._recovered_since[peer_id] = received_tick
                transitions.append((peer_id, prev, SuspicionState.RECOVERED.value))
        elif assessment.state == SuspicionState.SUSPECTED:
            prev = assessment.state.value
            if assessment.transition(
                SuspicionState.HEALTHY,
                received_tick,
                confidence=0.95,
                uncertainty=0.05,
                reason="heartbeat_restored",
            ):
                transitions.append((peer_id, prev, SuspicionState.HEALTHY.value))
        return transitions

    def record_vote(self, msg: Message, tick: int) -> None:
        target_id = str(msg.payload.get("target_id", ""))
        if not target_id or target_id == self.robot_id:
            return
        self.register_peer(target_id)
        state = SuspicionState(str(msg.payload["state"]))
        last_heard = msg.payload.get("last_heard_tick")
        self._votes.setdefault(target_id, {})[msg.sender_id] = PeerVote(
            voter_id=msg.sender_id,
            target_id=target_id,
            state=state,
            last_heard_target=int(last_heard) if last_heard is not None else None,
            tick=msg.send_time,
        )

    def _reachable_peers(self, current_tick: int) -> list[str]:
        fresh_window = max(self.config.heartbeat_interval * 3, self.config.suspect_timeout)
        reachable: list[str] = []
        for pid, assessment in self.assessments.items():
            if assessment.last_heard_tick is not None and current_tick - assessment.last_heard_tick <= fresh_window:
                reachable.append(pid)
        return reachable

    def _gossip_veto_window(self) -> int:
        if self.config.liveness_gossip_veto_window is not None:
            return self.config.liveness_gossip_veto_window
        return max(self.config.confirmed_fail_timeout, self.config.heartbeat_interval * 4)

    def export_liveness_map(self, current_tick: int, *, max_age: int | None = None) -> dict[str, int]:
        """Export self + fresh peer ``origin_send_tick`` entries for transitive gossip."""
        window = max_age if max_age is not None else self._gossip_veto_window()
        out: dict[str, int] = {self.robot_id: current_tick}
        for pid, origin_tick in self._peer_liveness.items():
            if pid != self.robot_id and (current_tick - origin_tick) < window:
                out[pid] = origin_tick
        return out

    def is_indirectly_alive(self, target_id: str, current_tick: int, reachable: set[str]) -> bool:
        """True iff local indirect evidence indicates ``target_id`` is alive within freshness bounds."""
        mode = self.config.indirect_liveness_mode
        if mode == "indirect_veto":
            return self._indirect_alive_count(target_id, current_tick, reachable) > 0
        if mode == "liveness_gossip":
            origin = self._peer_liveness.get(target_id)
            if origin is None:
                return False
            return (current_tick - origin) < self._gossip_veto_window()
        return False

    def _apply_confirmation_guards(
        self,
        peer_id: str,
        assessment: PeerAssessment,
        target_state: SuspicionState,
        uncertainty: float,
        reason: str,
        current_tick: int,
        reachable_set: set[str],
    ) -> tuple[SuspicionState, float, str]:
        if target_state != SuspicionState.CONFIRMED_FAILED:
            return (target_state, uncertainty, reason)
        if self.config.never_heard_cap_unreachable and assessment.last_heard_tick is None:
            return (SuspicionState.UNREACHABLE, max(uncertainty, 0.65), "never_heard_cap")
        if self.config.indirect_liveness_mode != "none" and self.is_indirectly_alive(
            peer_id, current_tick, reachable_set
        ):
            return (
                SuspicionState.UNREACHABLE,
                max(uncertainty, 0.60),
                f"{self.config.indirect_liveness_mode}_veto",
            )
        return (target_state, uncertainty, reason)

    def _indirect_alive_count(self, target_id: str, current_tick: int, reachable: set[str]) -> int:
        reports = self._indirect_alive.get(target_id, {})
        window = max(self.config.heartbeat_interval * 3, self.config.suspect_timeout)
        count = 0
        for reporter_id, reported_tick in reports.items():
            if reporter_id in reachable and current_tick - reported_tick <= window:
                count += 1
        return count

    def _vote_failure_fraction(self, target_id: str, current_tick: int, reachable: set[str]) -> float | None:
        if not reachable:
            return None
        votes = self._votes.get(target_id, {})
        ttl = self.config.consensus_vote_ttl
        valid_voters = 0
        fail_votes = 0
        for voter_id, vote in votes.items():
            if voter_id == target_id or voter_id not in reachable:
                continue
            if current_tick - vote.tick <= ttl:
                valid_voters += 1
                if vote.state in {SuspicionState.UNREACHABLE, SuspicionState.CONFIRMED_FAILED}:
                    fail_votes += 1
        if valid_voters == 0:
            return None
        return fail_votes / valid_voters

    def evaluate_all(
        self,
        current_tick: int,
        seq_allocator: _SeqAllocator,
    ) -> tuple[list[tuple[str, str, str]], list[Message]]:
        """Evaluate every known peer and emit transitions + optional consensus votes."""
        transitions: list[tuple[str, str, str]] = []
        outgoing: list[Message] = []

        reachable_list = self._reachable_peers(current_tick)
        reachable_set = set(reachable_list)
        total_peers = len(self.assessments)
        unreach_now = sum(
            1
            for a in self.assessments.values()
            if a.state in {SuspicionState.SUSPECTED, SuspicionState.UNREACHABLE, SuspicionState.CONFIRMED_FAILED}
        )
        frac_unreach = (unreach_now / total_peers) if total_peers > 0 else 0.0
        team_avg_loss = self.heartbeats.mean_observed_loss()

        for peer_id in sorted(self.assessments):
            assessment = self.assessments[peer_id]
            stats = self.heartbeats.get(peer_id)
            elapsed = self.heartbeats.elapsed_since(peer_id, current_tick)

            # Handle stabilization window for RECOVERED -> HEALTHY
            if assessment.state == SuspicionState.RECOVERED:
                rec_tick = self._recovered_since.get(peer_id, current_tick)
                if elapsed < max(self.config.heartbeat_interval * 2, self.config.suspect_timeout):
                    if current_tick - rec_tick >= self.config.recovery_stabilization_ticks:
                        prev = assessment.state.value
                        if assessment.transition(
                            SuspicionState.HEALTHY,
                            current_tick,
                            confidence=0.95,
                            uncertainty=0.05,
                            reason="recovery_stabilized",
                        ):
                            transitions.append((peer_id, prev, SuspicionState.HEALTHY.value))
                    continue

            prev = assessment.state.value
            if self.config.detector == FailureDetectorType.CLASSIFIER:
                indirect = self._indirect_alive_count(peer_id, current_tick, reachable_set)
                vote_frac = self._vote_failure_fraction(peer_id, current_tick, reachable_set)
                ev_bundle = FailureEvidence(
                    elapsed_since_heartbeat=elapsed,
                    expected_interval=self.config.heartbeat_interval,
                    sample_count=stats.sample_count if stats is not None else 0,
                    peer_loss_estimate=stats.estimated_loss_rate if stats and stats.received_count > 0 else None,
                    team_avg_loss_estimate=team_avg_loss,
                    reachable_neighbor_count=len(reachable_list),
                    fraction_peers_currently_unreachable=frac_unreach,
                    indirect_alive_reports=indirect,
                    neighbor_failed_vote_fraction=vote_frac,
                    last_reported_progress_delta=None,
                )
                result = self.classifier.classify(ev_bundle)
                target_state = result.state
                c_unc = result.uncertainty
                c_reason = result.rationale
                target_state, c_unc, c_reason = self._apply_confirmation_guards(
                    peer_id, assessment, target_state, c_unc, c_reason, current_tick, reachable_set
                )
                changed = assessment.transition(
                    target_state,
                    current_tick,
                    confidence=1.0 - c_unc * 0.5,
                    uncertainty=c_unc,
                    evidence={
                        "p_node_failure": result.p_node_failure,
                        "p_comm_loss": result.p_comm_loss,
                        "elapsed": elapsed,
                        "used": list(result.evidence_used),
                    },
                    evidence_missing=result.evidence_missing,
                    reason=c_reason,
                )
            else:
                decision = self.base_detector.evaluate(peer_id, stats, elapsed, current_tick)
                target_state = decision.state
                reason = decision.reason
                uncertainty = decision.uncertainty
                confidence = decision.confidence
                evidence = dict(decision.evidence) if decision.evidence else {}
                missing: tuple[str, ...] = ()

                if self.config.detector == FailureDetectorType.CONSENSUS:
                    indirect = self._indirect_alive_count(peer_id, current_tick, reachable_set)
                    vote_frac = self._vote_failure_fraction(peer_id, current_tick, reachable_set)
                    evidence["indirect_alive"] = indirect
                    evidence["vote_fail_frac"] = vote_frac
                    evidence["reachable_neighbors"] = len(reachable_list)
                    if target_state == SuspicionState.CONFIRMED_FAILED:
                        if self.config.consensus_require_neighbor and len(reachable_list) == 0:
                            target_state = SuspicionState.UNREACHABLE
                            uncertainty = max(uncertainty, 0.75)
                            reason = "consensus_hold:self_isolated"
                            missing = ("neighbor_votes",)
                        elif indirect > 0:
                            target_state = SuspicionState.UNREACHABLE
                            uncertainty = max(uncertainty, 0.60)
                            reason = f"consensus_hold:indirect_alive={indirect}"
                        elif vote_frac is None:
                            target_state = SuspicionState.UNREACHABLE
                            uncertainty = max(uncertainty, 0.65)
                            reason = "consensus_hold:awaiting_votes"
                            missing = ("neighbor_votes",)
                        elif vote_frac < self.config.consensus_quorum_fraction:
                            target_state = SuspicionState.UNREACHABLE
                            uncertainty = max(uncertainty, 0.55)
                            reason = f"consensus_hold:quorum={vote_frac:.2f}<{self.config.consensus_quorum_fraction}"
                        else:
                            reason = f"consensus_confirmed:quorum={vote_frac:.2f}"

                target_state, uncertainty, reason = self._apply_confirmation_guards(
                    peer_id, assessment, target_state, uncertainty, reason, current_tick, reachable_set
                )
                changed = assessment.transition(
                    target_state,
                    current_tick,
                    confidence=confidence,
                    uncertainty=uncertainty,
                    phi_value=decision.phi_value,
                    evidence=evidence,
                    evidence_missing=missing,
                    reason=reason,
                )

            if changed:
                transitions.append((peer_id, prev, assessment.state.value))

            # Broadcast consensus failure vote when suspected/unreachable/confirmed
            if self.config.detector in {
                FailureDetectorType.CONSENSUS,
                FailureDetectorType.CLASSIFIER,
            } and assessment.state in {
                SuspicionState.SUSPECTED,
                SuspicionState.UNREACHABLE,
                SuspicionState.CONFIRMED_FAILED,
            }:
                last_sent = self._last_vote_sent.get(peer_id)
                if (
                    last_sent is None
                    or last_sent[1] != assessment.state
                    or current_tick - last_sent[0] >= self.config.heartbeat_interval * 2
                ):
                    seq = seq_allocator.allocate_msg_seq()
                    outgoing.append(
                        Message(
                            msg_id=f"{self.robot_id}:fv:{seq}",
                            sender_id=self.robot_id,
                            receiver_id=None,
                            msg_type=MessageType.FAILURE_VOTE,
                            payload={
                                "target_id": peer_id,
                                "state": assessment.state.value,
                                "last_heard_tick": assessment.last_heard_tick,
                            },
                            send_time=current_tick,
                            seq_num=seq,
                        )
                    )
                    self._last_vote_sent[peer_id] = (current_tick, assessment.state)

        return (transitions, outgoing)

    def get_state(self, peer_id: str) -> SuspicionState:
        a = self.assessments.get(peer_id)
        return a.state if a is not None else SuspicionState.HEALTHY

    def _active_peer_count(self) -> int:
        return sum(
            1
            for a in self.assessments.values()
            if a.state in {SuspicionState.HEALTHY, SuspicionState.RECOVERED}
        )

    def is_self_isolated(self, current_tick: int) -> bool:
        """True if robot has known peers and lacks fresh or healthy team contact.

        Combines two consistent local checks:
        1. Classic silence timeout: after ``unreachable_timeout``, zero peers
           heard within ``fresh_window``.
        2. Team-wide detector unanimity (for teams with >= 2 known peers):
           when every known peer is simultaneously SUSPECTED, UNREACHABLE, or
           CONFIRMED_FAILED (zero HEALTHY/RECOVERED peers), classify the observer
           as locally isolated immediately so fast detectors (IMMEDIATE,
           ADAPTIVE_EWMA, PHI_ACCRUAL) or ``immediate_on_suspect`` cannot
           release peers' tasks before ``fresh_window`` / ``unreachable_timeout``.
        """
        if not self.assessments:
            return False
        if (
            current_tick - self._reset_tick >= self.config.unreachable_timeout
            and len(self._reachable_peers(current_tick)) == 0
        ):
            return True
        return len(self.assessments) >= 2 and self._active_peer_count() == 0

    def observed_loss_map(self) -> dict[str, float]:
        return {
            pid: s.estimated_loss_rate
            for pid, s in self.heartbeats.all_stats().items()
            if s.received_count > 0
        }

    def reset_for_recovery(self, tick: int) -> None:
        """Clear stale peer suspicion/heartbeat history when this robot physically recovers."""
        self.heartbeats = HeartbeatTracker(
            heartbeat_interval=self.config.heartbeat_interval,
            window_size=self.config.phi_window_size,
            ewma_alpha=self.config.adaptive_alpha,
            ewma_beta=self.config.adaptive_beta,
            origin_tick=tick,
        )
        known = sorted(self.assessments.keys())
        self.assessments = {pid: PeerAssessment(peer_id=pid) for pid in known}
        self._votes.clear()
        self._indirect_alive.clear()
        self._last_vote_sent.clear()
        self._recovered_since.clear()
        self._last_hb_sent_tick.clear()
        self._peer_liveness.clear()
        self._reset_tick = tick

