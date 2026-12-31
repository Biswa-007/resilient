"""Extensible evidence-based failure classifier interface and baseline heuristic."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from resilient.fault_detection.suspicion_state import SuspicionState


@dataclass(frozen=True, slots=True)
class FailureEvidence:
    """Optional multi-source evidence bundle; missing fields stay ``None``."""

    elapsed_since_heartbeat: int
    expected_interval: int
    sample_count: int = 0
    peer_loss_estimate: float | None = None
    team_avg_loss_estimate: float | None = None
    reachable_neighbor_count: int | None = None
    fraction_peers_currently_unreachable: float | None = None
    indirect_alive_reports: int | None = None
    neighbor_failed_vote_fraction: float | None = None
    last_reported_progress_delta: float | None = None


@dataclass(frozen=True, slots=True)
class ClassificationResult:
    """Structured classifier output preserving explicit uncertainty and missing evidence."""

    state: SuspicionState
    p_node_failure: float
    p_comm_loss: float
    uncertainty: float
    evidence_used: tuple[str, ...] = field(default_factory=tuple)
    evidence_missing: tuple[str, ...] = field(default_factory=tuple)
    rationale: str = ""


class FailureClassifier(ABC):
    """Abstract interface for future learned or probabilistic failure classifiers."""

    @abstractmethod
    def classify(self, evidence: FailureEvidence) -> ClassificationResult:
        """Estimate failure vs communication-loss state with explicit uncertainty."""


class EvidenceBasedFailureClassifier(FailureClassifier):
    """Extensible rule-based baseline classifier (NOT claimed as novel or optimal).

    Combines whatever evidence fields are present without silently imputing
    missing evidence as zero; missing channels raise ``uncertainty`` directly.
    """

    def __init__(
        self,
        *,
        confirm_threshold: float = 0.70,
        unreachable_threshold: float = 0.45,
        suspect_ratio: float = 3.0,
    ) -> None:
        self.confirm_threshold = confirm_threshold
        self.unreachable_threshold = unreachable_threshold
        self.suspect_ratio = suspect_ratio

    def classify(self, evidence: FailureEvidence) -> ClassificationResult:
        used: list[str] = ["heartbeat_elapsed"]
        missing: list[str] = []
        notes: list[str] = []

        ratio = evidence.elapsed_since_heartbeat / max(1, evidence.expected_interval)
        if ratio < self.suspect_ratio:
            return ClassificationResult(
                state=SuspicionState.HEALTHY,
                p_node_failure=0.05,
                p_comm_loss=0.05,
                uncertainty=0.10,
                evidence_used=("heartbeat_elapsed",),
                evidence_missing=(),
                rationale="heartbeat_within_expected_window",
            )

        # Prior score driven by silence duration
        p_fail = min(0.85, max(0.15, (ratio - self.suspect_ratio) / 10.0 + 0.25))
        p_comm = 0.25

        # 1. Peer-specific packet loss estimate
        if evidence.peer_loss_estimate is not None:
            used.append("peer_loss_estimate")
            p_comm += 0.35 * evidence.peer_loss_estimate
            p_fail -= 0.15 * evidence.peer_loss_estimate
            notes.append(f"peer_loss={evidence.peer_loss_estimate:.2f}")
        else:
            missing.append("peer_loss_estimate")

        # 2. Team-wide correlated loss estimate
        if evidence.team_avg_loss_estimate is not None:
            used.append("team_avg_loss_estimate")
            p_comm += 0.30 * evidence.team_avg_loss_estimate
            p_fail -= 0.15 * evidence.team_avg_loss_estimate
            notes.append(f"team_loss={evidence.team_avg_loss_estimate:.2f}")
        else:
            missing.append("team_avg_loss_estimate")

        # 3. Correlated unreachability (suggests self-isolation or partition, not single failure)
        if evidence.fraction_peers_currently_unreachable is not None:
            used.append("fraction_peers_unreachable")
            frac_unreach = evidence.fraction_peers_currently_unreachable
            if frac_unreach >= 0.5:
                p_comm += 0.35 * frac_unreach
                p_fail -= 0.25 * frac_unreach
                notes.append(f"correlated_outage={frac_unreach:.2f}")
        else:
            missing.append("fraction_peers_unreachable")

        # 4. Indirect liveness proof from reachable neighbors
        if evidence.indirect_alive_reports is not None:
            used.append("indirect_alive_reports")
            if evidence.indirect_alive_reports > 0:
                p_comm += 0.45
                p_fail = min(p_fail, 0.15)
                notes.append(f"indirect_alive={evidence.indirect_alive_reports}")
        else:
            missing.append("indirect_alive_reports")

        # 5. Neighbor failure-vote quorum
        if evidence.neighbor_failed_vote_fraction is not None:
            used.append("neighbor_failed_vote_fraction")
            if evidence.neighbor_failed_vote_fraction >= 0.6:
                p_fail += 0.20 * evidence.neighbor_failed_vote_fraction
                notes.append(f"peer_votes={evidence.neighbor_failed_vote_fraction:.2f}")
        else:
            missing.append("neighbor_failed_vote_fraction")

        # 6. Reachable neighbors count (if self-isolated, cannot confirm failure!)
        if evidence.reachable_neighbor_count is not None:
            used.append("reachable_neighbor_count")
            if evidence.reachable_neighbor_count == 0:
                p_comm += 0.40
                p_fail = min(p_fail, 0.30)
                notes.append("observer_self_isolated")
        else:
            missing.append("reachable_neighbor_count")

        p_fail = max(0.0, min(1.0, p_fail))
        p_comm = max(0.0, min(1.0, p_comm))
        total_channels = 7.0
        sample_penalty = 0.20 if evidence.sample_count < 3 else 0.0
        uncertainty = max(0.10, min(0.95, len(missing) / total_channels + sample_penalty))

        if (
            evidence.indirect_alive_reports is not None and evidence.indirect_alive_reports > 0
        ) or (
            evidence.reachable_neighbor_count is not None and evidence.reachable_neighbor_count == 0
        ):
            state = SuspicionState.UNREACHABLE
        elif p_fail >= self.confirm_threshold and p_fail > p_comm:
            state = SuspicionState.CONFIRMED_FAILED
        elif ratio >= self.suspect_ratio * 2.0 or p_comm >= self.unreachable_threshold:
            state = SuspicionState.UNREACHABLE
        else:
            state = SuspicionState.SUSPECTED

        return ClassificationResult(
            state=state,
            p_node_failure=round(p_fail, 4),
            p_comm_loss=round(p_comm, 4),
            uncertainty=round(uncertainty, 4),
            evidence_used=tuple(used),
            evidence_missing=tuple(missing),
            rationale="; ".join(notes) if notes else f"silence_ratio={ratio:.2f}",
        )

