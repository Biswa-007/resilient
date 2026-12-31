"""Robot battery consumption model."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class BatteryModel:
    """Tracks normalized robot energy in ``[0.0, capacity]``."""

    capacity: float = 100.0
    level: float = 100.0
    idle_drain_per_tick: float = 0.01
    move_drain_per_unit: float = 0.05
    work_drain_per_unit: float = 0.08
    radio_drain_per_msg: float = 0.005
    low_threshold_fraction: float = 0.20
    fail_on_empty: bool = False

    def __post_init__(self) -> None:
        if self.capacity <= 0.0:
            raise ValueError(f"Battery capacity must be > 0, got {self.capacity}")
        self.level = max(0.0, min(self.capacity, float(self.level)))
        if not (0.0 <= self.low_threshold_fraction <= 1.0):
            raise ValueError("low_threshold_fraction must be in [0.0, 1.0]")

    @property
    def fraction(self) -> float:
        return self.level / self.capacity

    @property
    def is_low(self) -> bool:
        return self.fraction <= self.low_threshold_fraction

    @property
    def is_depleted(self) -> bool:
        return self.level <= 1e-9

    def estimate_task_cost(self, distance: float, execution_cost: float) -> float:
        """Estimate energy needed to travel ``distance`` and execute ``execution_cost``."""
        return (
            max(0.0, distance) * self.move_drain_per_unit
            + max(0.0, execution_cost) * self.work_drain_per_unit
        )

    def can_afford(self, energy: float, reserve_fraction: float = 0.0) -> bool:
        reserve = self.capacity * max(0.0, reserve_fraction)
        return self.level - max(0.0, energy) >= reserve - 1e-9

    def consume_idle(self) -> float:
        return self._drain(self.idle_drain_per_tick)

    def consume_move(self, distance: float) -> float:
        return self._drain(max(0.0, distance) * self.move_drain_per_unit)

    def consume_work(self, work_units: float) -> float:
        return self._drain(max(0.0, work_units) * self.work_drain_per_unit)

    def consume_radio(self, num_messages: int) -> float:
        return self._drain(max(0, num_messages) * self.radio_drain_per_msg)

    def recharge(self, amount: float) -> float:
        if amount < 0.0:
            raise ValueError("recharge amount must be >= 0")
        before = self.level
        self.level = min(self.capacity, self.level + amount)
        return self.level - before

    def _drain(self, amount: float) -> float:
        if amount <= 0.0:
            return 0.0
        before = self.level
        self.level = max(0.0, self.level - amount)
        return before - self.level

