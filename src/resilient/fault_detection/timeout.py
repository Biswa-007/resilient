"""Immediate and fixed-timeout failure detectors."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from resilient.fault_detection.heartbeat import PeerHeartbeatStats
from resilient.fault_detection.suspicion_state import SuspicionState


@dataclass(frozen=True, slots=True)
class DetectionDecision:
    """Output of a single local failure-detector evaluation."""

    state: SuspicionState
    confidence: float
    uncertainty: float
    phi_value: float | None = None
    reason: str = ""
    evidence: Mapping[str, float | int | str | bool | None] | None = None


class LocalFailureDetector(Protocol):
    """Protocol implemented by timeout and accrual failure detectors."""

    def evaluate(
        self,
        peer_id: str,
        stats: PeerHeartbeatStats | None,
        elapsed: int,
        current_tick: int,
    ) -> DetectionDecision: ...


class ImmediateTimeoutDetector:
    """Baseline detector declaring failure immediately after a small missed-heartbeat threshold."""

    def __init__(self, heartbeat_interval: int = 5, miss_multiplier: int = 2) -> None:
        if heartbeat_interval < 1 or miss_multiplier < 1:
            raise ValueError("heartbeat_interval and miss_multiplier must be >= 1")
        self.heartbeat_interval = heartbeat_interval
        self.miss_multiplier = miss_multiplier
        self.threshold = heartbeat_interval * miss_multiplier

    def evaluate(
        self,
        peer_id: str,
        stats: PeerHeartbeatStats | None,
        elapsed: int,
        current_tick: int,
    ) -> DetectionDecision:
        if current_tick < self.threshold and (stats is None or stats.last_received_tick is None):
            return DetectionDecision(
                state=SuspicionState.HEALTHY,
                confidence=0.6,
                uncertainty=0.4,
                reason="warmup",
                evidence={"elapsed": elapsed, "threshold": self.threshold},
            )
        if elapsed >= self.threshold:
            return DetectionDecision(
                state=SuspicionState.CONFIRMED_FAILED,
                confidence=0.8,
                uncertainty=0.3,
                reason=f"immediate_timeout:{elapsed}>={self.threshold}",
                evidence={"elapsed": elapsed, "threshold": self.threshold},
            )
        return DetectionDecision(
            state=SuspicionState.HEALTHY,
            confidence=0.95,
            uncertainty=0.05,
            reason="heartbeat_recent",
            evidence={"elapsed": elapsed, "threshold": self.threshold},
        )


class FixedTimeoutDetector:
    """Staged fixed-threshold timeout detector: HEALTHY -> SUSPECTED -> UNREACHABLE -> CONFIRMED_FAILED."""

    def __init__(
        self,
        suspect_timeout: int = 15,
        unreachable_timeout: int = 30,
        confirmed_fail_timeout: int = 60,
    ) -> None:
        if not (1 <= suspect_timeout <= unreachable_timeout <= confirmed_fail_timeout):
            raise ValueError("Fixed timeouts must satisfy 1 <= suspect <= unreachable <= confirmed")
        self.suspect_timeout = suspect_timeout
        self.unreachable_timeout = unreachable_timeout
        self.confirmed_fail_timeout = confirmed_fail_timeout

    def evaluate(
        self,
        peer_id: str,
        stats: PeerHeartbeatStats | None,
        elapsed: int,
        current_tick: int,
    ) -> DetectionDecision:
        ev = {
            "elapsed": elapsed,
            "suspect_timeout": self.suspect_timeout,
            "unreachable_timeout": self.unreachable_timeout,
            "confirmed_fail_timeout": self.confirmed_fail_timeout,
        }
        if current_tick < self.suspect_timeout and (
            stats is None or stats.last_received_tick is None
        ):
            return DetectionDecision(
                state=SuspicionState.HEALTHY,
                confidence=0.6,
                uncertainty=0.4,
                reason="warmup",
                evidence=ev,
            )
        if elapsed >= self.confirmed_fail_timeout:
            return DetectionDecision(
                state=SuspicionState.CONFIRMED_FAILED,
                confidence=0.85,
                uncertainty=0.20,
                reason=f"fixed_timeout_confirmed:{elapsed}>={self.confirmed_fail_timeout}",
                evidence=ev,
            )
        if elapsed >= self.unreachable_timeout:
            return DetectionDecision(
                state=SuspicionState.UNREACHABLE,
                confidence=0.75,
                uncertainty=0.35,
                reason=f"fixed_timeout_unreachable:{elapsed}>={self.unreachable_timeout}",
                evidence=ev,
            )
        if elapsed >= self.suspect_timeout:
            return DetectionDecision(
                state=SuspicionState.SUSPECTED,
                confidence=0.65,
                uncertainty=0.45,
                reason=f"fixed_timeout_suspect:{elapsed}>={self.suspect_timeout}",
                evidence=ev,
            )
        return DetectionDecision(
            state=SuspicionState.HEALTHY,
            confidence=0.95,
            uncertainty=0.05,
            reason="heartbeat_recent",
            evidence=ev,
        )

