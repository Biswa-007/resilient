"""Adaptive timeout (EWMA/variance + loss-aware) and Phi Accrual failure detectors."""

from __future__ import annotations

import math

import numpy as np

from resilient.fault_detection.heartbeat import PeerHeartbeatStats
from resilient.fault_detection.suspicion_state import SuspicionState
from resilient.fault_detection.timeout import DetectionDecision


class AdaptiveEWMADetector:
    """Loss- and jitter-adaptive timeout detector inspired by Jacobson/Karels RTO estimation.

    Adjusts timeout thresholds from observed heartbeat inter-arrival mean/deviation
    and sequence-gap packet loss estimates.
    """

    def __init__(
        self,
        *,
        heartbeat_interval: int = 5,
        margin_k: float = 4.0,
        min_timeout: int = 12,
        max_timeout: int = 150,
    ) -> None:
        self.heartbeat_interval = heartbeat_interval
        self.margin_k = margin_k
        self.min_timeout = min_timeout
        self.max_timeout = max_timeout

    def compute_timeout(self, stats: PeerHeartbeatStats | None) -> tuple[float, float, float]:
        """Return ``(suspect_t, unreachable_t, confirm_t)``."""
        if stats is None or stats.ewma_iat is None:
            base = float(self.heartbeat_interval)
            dev = 1.0
            loss = 0.0
        else:
            base = stats.ewma_iat
            dev = max(stats.ewma_dev, 1.0)
            loss = min(stats.estimated_loss_rate, 0.75)

        loss_scale = 1.0 / (1.0 - loss)
        confirm_t = (base + self.margin_k * dev) * loss_scale
        confirm_t = max(float(self.min_timeout), min(float(self.max_timeout), confirm_t))
        # Ensure suspect <= unreachable <= confirm monotonically
        suspect_t = max(float(self.heartbeat_interval + 1), confirm_t * 0.4)
        unreachable_t = max(suspect_t, confirm_t * 0.7)
        return (suspect_t, unreachable_t, confirm_t)

    def evaluate(
        self,
        peer_id: str,
        stats: PeerHeartbeatStats | None,
        elapsed: int,
        current_tick: int,
    ) -> DetectionDecision:
        suspect_t, unreachable_t, confirm_t = self.compute_timeout(stats)
        samples = stats.sample_count if stats is not None else 0
        uncertainty = max(0.10, min(0.80, 1.0 / (1.0 + 0.4 * samples)))
        ev = {
            "elapsed": elapsed,
            "suspect_t": round(suspect_t, 2),
            "unreachable_t": round(unreachable_t, 2),
            "confirm_t": round(confirm_t, 2),
            "samples": samples,
            "est_loss": round(stats.estimated_loss_rate, 3) if stats is not None else None,
        }
        if current_tick < suspect_t and (stats is None or stats.last_received_tick is None):
            return DetectionDecision(
                state=SuspicionState.HEALTHY,
                confidence=0.6,
                uncertainty=0.5,
                reason="warmup",
                evidence=ev,
            )
        if elapsed >= confirm_t:
            return DetectionDecision(
                state=SuspicionState.CONFIRMED_FAILED,
                confidence=1.0 - uncertainty * 0.5,
                uncertainty=uncertainty,
                reason=f"adaptive_ewma_confirm:{elapsed}>={confirm_t:.1f}",
                evidence=ev,
            )
        if elapsed >= unreachable_t:
            return DetectionDecision(
                state=SuspicionState.UNREACHABLE,
                confidence=0.75,
                uncertainty=min(1.0, uncertainty + 0.1),
                reason=f"adaptive_ewma_unreachable:{elapsed}>={unreachable_t:.1f}",
                evidence=ev,
            )
        if elapsed >= suspect_t:
            return DetectionDecision(
                state=SuspicionState.SUSPECTED,
                confidence=0.65,
                uncertainty=min(1.0, uncertainty + 0.15),
                reason=f"adaptive_ewma_suspect:{elapsed}>={suspect_t:.1f}",
                evidence=ev,
            )
        return DetectionDecision(
            state=SuspicionState.HEALTHY,
            confidence=0.95,
            uncertainty=uncertainty * 0.5,
            reason="heartbeat_recent",
            evidence=ev,
        )


class PhiAccrualDetector:
    """Phi Accrual Failure Detector (Hayashibara et al., IEEE SRDS 2004).

    Models heartbeat inter-arrival times as a normal distribution over a sliding
    window and outputs ``phi = -log10(P_later(elapsed))``.
    """

    def __init__(
        self,
        *,
        heartbeat_interval: int = 5,
        min_samples: int = 4,
        phi_suspect: float = 1.5,
        phi_unreachable: float = 3.0,
        phi_confirm: float = 6.0,
        min_std: float = 1.0,
    ) -> None:
        self.heartbeat_interval = heartbeat_interval
        self.min_samples = min_samples
        self.phi_suspect = phi_suspect
        self.phi_unreachable = phi_unreachable
        self.phi_confirm = phi_confirm
        self.min_std = min_std

    def compute_phi(self, stats: PeerHeartbeatStats | None, elapsed: int) -> tuple[float, float, float, float]:
        """Return ``(phi, mean, std, uncertainty)``."""
        if stats is None or stats.sample_count < self.min_samples:
            mean = float(self.heartbeat_interval)
            std = max(self.min_std, float(self.heartbeat_interval) * 0.5)
            samples = stats.sample_count if stats is not None else 0
            uncertainty = 0.75 if samples == 0 else max(0.35, 1.0 - samples / (self.min_samples + 1))
        else:
            arr = np.asarray(stats.inter_arrival_times, dtype=float)
            mean = float(np.mean(arr))
            std = max(self.min_std, float(np.std(arr, ddof=1)))
            uncertainty = max(0.08, min(0.40, 1.5 / math.sqrt(len(arr))))

        z = (float(elapsed) - mean) / std
        # Upper-tail normal survival probability P(X >= elapsed) = 0.5 * erfc(z / sqrt(2))
        p_later = 0.5 * math.erfc(z / math.sqrt(2.0))
        p_later = max(1e-16, min(1.0, p_later))
        phi = -math.log10(p_later)
        return (phi, mean, std, uncertainty)

    def evaluate(
        self,
        peer_id: str,
        stats: PeerHeartbeatStats | None,
        elapsed: int,
        current_tick: int,
    ) -> DetectionDecision:
        if current_tick < self.heartbeat_interval * 2 and (
            stats is None or stats.last_received_tick is None
        ):
            return DetectionDecision(
                state=SuspicionState.HEALTHY,
                confidence=0.6,
                uncertainty=0.6,
                phi_value=0.0,
                reason="warmup",
                evidence={"elapsed": elapsed, "phi": 0.0},
            )
        phi, mean, std, uncertainty = self.compute_phi(stats, elapsed)
        ev = {
            "elapsed": elapsed,
            "phi": round(phi, 3),
            "iat_mean": round(mean, 2),
            "iat_std": round(std, 2),
            "samples": stats.sample_count if stats is not None else 0,
        }
        if phi >= self.phi_confirm:
            return DetectionDecision(
                state=SuspicionState.CONFIRMED_FAILED,
                confidence=max(0.5, 1.0 - uncertainty * 0.5),
                uncertainty=uncertainty,
                phi_value=phi,
                reason=f"phi_confirm:{phi:.2f}>={self.phi_confirm}",
                evidence=ev,
            )
        if phi >= self.phi_unreachable:
            return DetectionDecision(
                state=SuspicionState.UNREACHABLE,
                confidence=0.75,
                uncertainty=min(1.0, uncertainty + 0.1),
                phi_value=phi,
                reason=f"phi_unreachable:{phi:.2f}>={self.phi_unreachable}",
                evidence=ev,
            )
        if phi >= self.phi_suspect:
            return DetectionDecision(
                state=SuspicionState.SUSPECTED,
                confidence=0.65,
                uncertainty=min(1.0, uncertainty + 0.15),
                phi_value=phi,
                reason=f"phi_suspect:{phi:.2f}>={self.phi_suspect}",
                evidence=ev,
            )
        return DetectionDecision(
            state=SuspicionState.HEALTHY,
            confidence=0.95,
            uncertainty=uncertainty * 0.5,
            phi_value=phi,
            reason="phi_normal",
            evidence=ev,
        )

