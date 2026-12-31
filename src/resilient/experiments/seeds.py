"""Deterministic independent random-seed derivation using numpy SeedSequence."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, slots=True)
class SeedManager:
    """Derives isolated per-subsystem RNG streams from a single master seed."""

    master_seed: int

    def spawn(self, count: int = 6) -> list[np.random.Generator]:
        seq = np.random.SeedSequence(self.master_seed)
        return [np.random.default_rng(s) for s in seq.spawn(count)]

    @staticmethod
    def seed_range(start: int, count: int) -> list[int]:
        if count < 1:
            raise ValueError("count must be >= 1")
        return list(range(start, start + count))

