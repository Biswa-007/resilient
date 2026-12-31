"""Failure-detector suspicion states and peer assessment records."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class SuspicionState(StrEnum):
    """Per-peer liveness/reachability suspicion states."""

    HEALTHY = "HEALTHY"
    SUSPECTED = "SUSPECTED"
    UNREACHABLE = "UNREACHABLE"
    CONFIRMED_FAILED = "CONFIRMED_FAILED"
    RECOVERED = "RECOVERED"


@dataclass(slots=True)
class PeerAssessment:
    """Local failure-detector assessment of a single peer robot."""

    peer_id: str
    state: SuspicionState = SuspicionState.HEALTHY
    confidence: float = 1.0  # confidence in `state` in [0, 1]
    uncertainty: float = 0.0  # epistemic/evidence uncertainty in [0, 1]
    phi_value: float | None = None
    last_transition_tick: int = 0
    last_heard_tick: int | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    evidence_missing: tuple[str, ...] = field(default_factory=tuple)
    reason: str = "initial"
    transition_history: list[tuple[int, str, str]] = field(default_factory=list)

    def transition(
        self,
        new_state: SuspicionState,
        tick: int,
        *,
        confidence: float = 1.0,
        uncertainty: float = 0.0,
        phi_value: float | None = None,
        evidence: dict[str, Any] | None = None,
        evidence_missing: tuple[str, ...] = (),
        reason: str = "",
    ) -> bool:
        """Update state and record transition if changed. Returns True on state change."""
        self.confidence = max(0.0, min(1.0, confidence))
        self.uncertainty = max(0.0, min(1.0, uncertainty))
        self.phi_value = phi_value
        if evidence is not None:
            self.evidence = dict(evidence)
        self.evidence_missing = evidence_missing
        if reason:
            self.reason = reason
        if new_state == self.state:
            return False
        prev = self.state
        self.state = new_state
        self.last_transition_tick = tick
        self.transition_history.append((tick, prev.value, new_state.value))
        return True

