"""Packet loss models: None, Bernoulli, Gilbert-Elliott, Distance-based, and Composite."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

import numpy as np

from resilient.utils.validation import ensure_positive, ensure_probability


class PacketLossModel(ABC):
    """Abstract channel packet-loss model evaluated independently per hop."""

    @abstractmethod
    def should_drop(
        self,
        sender_id: str,
        receiver_id: str,
        distance: float,
        tick: int,
        rng: np.random.Generator,
    ) -> bool:
        """Return True if the transmitted frame is dropped by the channel."""

    def drop_probability(self, sender_id: str, receiver_id: str, distance: float) -> float:
        """Return current expected drop probability in ``[0, 1]`` for diagnostics."""
        return 0.0

    def reset(self) -> None:  # noqa: B027
        """Reset any internal channel state (e.g., Markov states)."""


class NoLossModel(PacketLossModel):
    """Ideal lossless channel."""

    def should_drop(
        self,
        sender_id: str,
        receiver_id: str,
        distance: float,
        tick: int,
        rng: np.random.Generator,
    ) -> bool:
        return False

    def drop_probability(self, sender_id: str, receiver_id: str, distance: float) -> float:
        return 0.0


class BernoulliLossModel(PacketLossModel):
    """Independent and identically distributed Bernoulli packet drops."""

    def __init__(self, loss_prob: float) -> None:
        self.loss_prob = ensure_probability(loss_prob, "loss_prob")

    def should_drop(
        self,
        sender_id: str,
        receiver_id: str,
        distance: float,
        tick: int,
        rng: np.random.Generator,
    ) -> bool:
        if self.loss_prob <= 0.0:
            return False
        if self.loss_prob >= 1.0:
            return True
        return bool(rng.random() < self.loss_prob)

    def drop_probability(self, sender_id: str, receiver_id: str, distance: float) -> float:
        return self.loss_prob


class GilbertElliottLossModel(PacketLossModel):
    """Two-state Markov chain model for correlated/bursty packet loss.

    Maintains independent channel state (GOOD=0, BAD=1) per directed link ``(u, v)``.
    """

    GOOD = 0
    BAD = 1

    def __init__(
        self,
        p_gb: float = 0.05,
        p_bg: float = 0.20,
        eps_good: float = 0.01,
        eps_bad: float = 0.80,
    ) -> None:
        self.p_gb = ensure_probability(p_gb, "p_gb")
        self.p_bg = ensure_probability(p_bg, "p_bg")
        self.eps_good = ensure_probability(eps_good, "eps_good")
        self.eps_bad = ensure_probability(eps_bad, "eps_bad")
        self._link_state: dict[tuple[str, str], int] = {}

    @property
    def steady_state_loss(self) -> float:
        denom = self.p_gb + self.p_bg
        if denom == 0.0:
            return self.eps_good
        pi_bad = self.p_gb / denom
        return (1.0 - pi_bad) * self.eps_good + pi_bad * self.eps_bad

    @property
    def mean_burst_length(self) -> float:
        if self.p_bg <= 0.0:
            return float("inf")
        return 1.0 / self.p_bg

    def link_state(self, sender_id: str, receiver_id: str) -> int:
        return self._link_state.get((sender_id, receiver_id), self.GOOD)

    def should_drop(
        self,
        sender_id: str,
        receiver_id: str,
        distance: float,
        tick: int,
        rng: np.random.Generator,
    ) -> bool:
        key = (sender_id, receiver_id)
        state = self._link_state.get(key, self.GOOD)
        # Advance Markov chain on packet transmission attempt
        u_trans = float(rng.random())
        if state == self.GOOD:
            if u_trans < self.p_gb:
                state = self.BAD
        elif u_trans < self.p_bg:
            state = self.GOOD
        self._link_state[key] = state
        eps = self.eps_bad if state == self.BAD else self.eps_good
        return bool(rng.random() < eps)

    def drop_probability(self, sender_id: str, receiver_id: str, distance: float) -> float:
        state = self._link_state.get((sender_id, receiver_id), self.GOOD)
        return self.eps_bad if state == self.BAD else self.eps_good

    def reset(self) -> None:
        self._link_state.clear()


class DistanceBasedLossModel(PacketLossModel):
    """Smooth distance-dependent drop probability model."""

    def __init__(
        self,
        min_range: float = 20.0,
        max_range: float = 80.0,
        base_loss: float = 0.02,
        exponent: float = 2.0,
    ) -> None:
        if min_range < 0.0:
            raise ValueError(f"min_range must be >= 0, got {min_range}")
        if max_range <= min_range:
            raise ValueError(f"max_range ({max_range}) must be > min_range ({min_range})")
        self.min_range = float(min_range)
        self.max_range = float(max_range)
        self.base_loss = ensure_probability(base_loss, "base_loss")
        self.exponent = ensure_positive(exponent, "exponent")

    def drop_probability(self, sender_id: str, receiver_id: str, distance: float) -> float:
        if distance <= self.min_range:
            return self.base_loss
        if distance >= self.max_range:
            return 1.0
        frac = (distance - self.min_range) / (self.max_range - self.min_range)
        return float(self.base_loss + (1.0 - self.base_loss) * (frac**self.exponent))

    def should_drop(
        self,
        sender_id: str,
        receiver_id: str,
        distance: float,
        tick: int,
        rng: np.random.Generator,
    ) -> bool:
        p = self.drop_probability(sender_id, receiver_id, distance)
        if p <= 0.0:
            return False
        if p >= 1.0:
            return True
        return bool(rng.random() < p)


class CompositeLossModel(PacketLossModel):
    """Combines multiple independent loss models (frame survives iff all pass)."""

    def __init__(self, models: Sequence[PacketLossModel]) -> None:
        self.models = tuple(models)

    def should_drop(
        self,
        sender_id: str,
        receiver_id: str,
        distance: float,
        tick: int,
        rng: np.random.Generator,
    ) -> bool:
        dropped = False
        # Evaluate every model so stateful models (e.g. Gilbert-Elliott) advance consistently.
        for model in self.models:
            if model.should_drop(sender_id, receiver_id, distance, tick, rng):
                dropped = True
        return dropped

    def drop_probability(self, sender_id: str, receiver_id: str, distance: float) -> float:
        survival = 1.0
        for model in self.models:
            survival *= 1.0 - model.drop_probability(sender_id, receiver_id, distance)
        return 1.0 - survival

    def reset(self) -> None:
        for model in self.models:
            model.reset()

