"""Message delivery delay (latency) models guaranteeing non-negative integer tick delays."""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np


class LatencyModel(ABC):
    """Abstract latency model returning an integer tick delay ``>= min_delay``."""

    @abstractmethod
    def sample_delay(self, distance: float, rng: np.random.Generator) -> int:
        """Sample delivery delay in integer ticks."""


class ConstantLatencyModel(LatencyModel):
    """Deterministic constant tick delay."""

    def __init__(self, delay: int = 1) -> None:
        if delay < 0:
            raise ValueError(f"Constant delay must be >= 0, got {delay}")
        self.delay = int(delay)

    def sample_delay(self, distance: float, rng: np.random.Generator) -> int:
        return self.delay


class UniformLatencyModel(LatencyModel):
    """Discrete uniform tick delay over ``[low, high]`` inclusive."""

    def __init__(self, low: int = 1, high: int = 4) -> None:
        if low < 0 or high < low:
            raise ValueError(f"Invalid uniform latency bounds: [{low}, {high}]")
        self.low = int(low)
        self.high = int(high)

    def sample_delay(self, distance: float, rng: np.random.Generator) -> int:
        return int(rng.integers(self.low, self.high + 1))


class ClippedNormalLatencyModel(LatencyModel):
    """Rounded Gaussian tick delay clipped to ``[min_delay, max_delay]``."""

    def __init__(
        self,
        mean: float = 2.0,
        std: float = 1.0,
        min_delay: int = 1,
        max_delay: int = 50,
    ) -> None:
        if min_delay < 0 or max_delay < min_delay or std < 0.0:
            raise ValueError("Invalid ClippedNormalLatencyModel parameters")
        self.mean = float(mean)
        self.std = float(std)
        self.min_delay = int(min_delay)
        self.max_delay = int(max_delay)

    def sample_delay(self, distance: float, rng: np.random.Generator) -> int:
        raw = self.mean if self.std == 0.0 else float(rng.normal(self.mean, self.std))
        return max(self.min_delay, min(self.max_delay, round(raw)))


class DistanceBasedLatencyModel(LatencyModel):
    """Propagation delay proportional to link distance."""

    def __init__(
        self,
        base_delay: int = 1,
        scale_per_unit: float = 0.05,
        max_delay: int = 50,
    ) -> None:
        if base_delay < 0 or scale_per_unit < 0.0 or max_delay < base_delay:
            raise ValueError("Invalid DistanceBasedLatencyModel parameters")
        self.base_delay = int(base_delay)
        self.scale_per_unit = float(scale_per_unit)
        self.max_delay = int(max_delay)

    def sample_delay(self, distance: float, rng: np.random.Generator) -> int:
        raw = self.base_delay + self.scale_per_unit * max(0.0, distance)
        return max(self.base_delay, min(self.max_delay, round(raw)))


class HeavyTailLatencyModel(LatencyModel):
    """Normal baseline delay with occasional heavy spikes (models delayed heartbeats/reordering)."""

    def __init__(
        self,
        base_delay: int = 1,
        spike_prob: float = 0.05,
        spike_delay: int = 15,
        max_delay: int = 50,
    ) -> None:
        if base_delay < 0 or not (0.0 <= spike_prob <= 1.0) or spike_delay < base_delay:
            raise ValueError("Invalid HeavyTailLatencyModel parameters")
        self.base_delay = int(base_delay)
        self.spike_prob = float(spike_prob)
        self.spike_delay = int(spike_delay)
        self.max_delay = int(max_delay)

    def sample_delay(self, distance: float, rng: np.random.Generator) -> int:
        if float(rng.random()) < self.spike_prob:
            return min(self.max_delay, self.spike_delay)
        return min(self.max_delay, self.base_delay)

