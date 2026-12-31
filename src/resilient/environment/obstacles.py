"""Obstacle geometry primitives for the 2D simulation world."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

Point2D = tuple[float, float]


class Obstacle(Protocol):
    """Protocol for 2D obstacles."""

    @property
    def obstacle_id(self) -> str: ...

    def contains(self, x: float, y: float, margin: float = 0.0) -> bool: ...

    def intersects_segment(self, p1: Point2D, p2: Point2D) -> bool: ...

    def to_dict(self) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class CircleObstacle:
    """Circular obstacle."""

    obstacle_id: str
    cx: float
    cy: float
    radius: float

    def __post_init__(self) -> None:
        if self.radius <= 0.0:
            raise ValueError(f"CircleObstacle radius must be > 0, got {self.radius}")

    def contains(self, x: float, y: float, margin: float = 0.0) -> bool:
        r = self.radius + max(margin, 0.0)
        return (x - self.cx) ** 2 + (y - self.cy) ** 2 <= r * r

    def intersects_segment(self, p1: Point2D, p2: Point2D) -> bool:
        dx = p2[0] - p1[0]
        dy = p2[1] - p1[1]
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq == 0.0:
            return self.contains(p1[0], p1[1])
        t = ((self.cx - p1[0]) * dx + (self.cy - p1[1]) * dy) / seg_len_sq
        t = max(0.0, min(1.0, t))
        closest_x = p1[0] + t * dx
        closest_y = p1[1] + t * dy
        return (closest_x - self.cx) ** 2 + (closest_y - self.cy) ** 2 <= self.radius**2

    def to_dict(self) -> dict[str, object]:
        return {
            "type": "circle",
            "obstacle_id": self.obstacle_id,
            "cx": self.cx,
            "cy": self.cy,
            "radius": self.radius,
        }


@dataclass(frozen=True, slots=True)
class RectObstacle:
    """Axis-aligned rectangular obstacle."""

    obstacle_id: str
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def __post_init__(self) -> None:
        if self.x_max <= self.x_min or self.y_max <= self.y_min:
            raise ValueError(
                f"RectObstacle bounds invalid: ({self.x_min}, {self.y_min})..({self.x_max}, {self.y_max})"
            )

    def contains(self, x: float, y: float, margin: float = 0.0) -> bool:
        m = max(margin, 0.0)
        return (
            self.x_min - m <= x <= self.x_max + m
            and self.y_min - m <= y <= self.y_max + m
        )

    def intersects_segment(self, p1: Point2D, p2: Point2D) -> bool:
        """Liang-Barsky segment-AABB intersection check."""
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
            if math.isclose(p, 0.0, abs_tol=1e-12):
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
            "type": "rect",
            "obstacle_id": self.obstacle_id,
            "x_min": self.x_min,
            "y_min": self.y_min,
            "x_max": self.x_max,
            "y_max": self.y_max,
        }

