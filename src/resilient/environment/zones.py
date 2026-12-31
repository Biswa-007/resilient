"""Named spatial zones in the simulation world."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from resilient.environment.obstacles import Point2D


class ZoneType(StrEnum):
    """Semantic zone classifications."""

    SEARCH = "search"
    BASE = "base"
    HAZARD = "hazard"
    COMM_DEAD_ZONE = "comm_dead_zone"
    COMM_DEGRADED = "comm_degraded"


@dataclass(frozen=True, slots=True)
class Zone:
    """Axis-aligned rectangular world zone."""

    zone_id: str
    zone_type: ZoneType
    x_min: float
    y_min: float
    x_max: float
    y_max: float
    attenuation: float = 0.0  # extra drop probability in [0, 1] for comm zones

    def __post_init__(self) -> None:
        if self.x_max <= self.x_min or self.y_max <= self.y_min:
            raise ValueError(
                f"Zone bounds invalid: ({self.x_min}, {self.y_min})..({self.x_max}, {self.y_max})"
            )
        if not (0.0 <= self.attenuation <= 1.0):
            raise ValueError(f"Zone attenuation must be in [0, 1], got {self.attenuation}")

    def contains(self, x: float, y: float) -> bool:
        return self.x_min <= x <= self.x_max and self.y_min <= y <= self.y_max

    def center(self) -> Point2D:
        return ((self.x_min + self.x_max) * 0.5, (self.y_min + self.y_max) * 0.5)

    def intersects_segment(self, p1: Point2D, p2: Point2D) -> bool:
        x0, y0 = p1
        dx = p2[0] - x0
        dy = p2[1] - y0
        t0, t1 = 0.0, 1.0
        for p, q in (
            (-dx, x0 - self.x_min),
            (dx, self.x_max - x0),
            (-dy, y0 - self.y_min),
            (dy, self.y_max - y0),
        ):
            if abs(p) < 1e-12:
                if q < 0.0:
                    return False
            else:
                r = q / p
                if p < 0.0:
                    if r > t1:
                        return False
                    t0 = max(t0, r)
                else:
                    if r < t0:
                        return False
                    t1 = min(t1, r)
        return t0 <= t1

    def to_dict(self) -> dict[str, object]:
        return {
            "zone_id": self.zone_id,
            "zone_type": self.zone_type.value,
            "x_min": self.x_min,
            "y_min": self.y_min,
            "x_max": self.x_max,
            "y_max": self.y_max,
            "attenuation": self.attenuation,
        }

