"""Simulation world container combining bounds, obstacles, zones, and spatial queries."""

from __future__ import annotations

from collections.abc import Sequence

from resilient.environment.map import GridMap
from resilient.environment.obstacles import Obstacle, Point2D
from resilient.environment.zones import Zone, ZoneType


class World:
    """2D continuous simulation arena with optional obstacles and semantic zones."""

    def __init__(
        self,
        width: float = 100.0,
        height: float = 100.0,
        obstacles: Sequence[Obstacle] = (),
        zones: Sequence[Zone] = (),
        grid_resolution: float = 2.0,
    ) -> None:
        if width <= 0.0 or height <= 0.0:
            raise ValueError(f"World dimensions must be > 0, got ({width}, {height})")
        self.width = float(width)
        self.height = float(height)
        self.obstacles: tuple[Obstacle, ...] = tuple(obstacles)
        self.zones: tuple[Zone, ...] = tuple(zones)
        self.grid_map = GridMap(
            width=self.width,
            height=self.height,
            resolution=grid_resolution,
            obstacles=self.obstacles,
        )

    def in_bounds(self, x: float, y: float) -> bool:
        return 0.0 <= x <= self.width and 0.0 <= y <= self.height

    def clamp(self, x: float, y: float) -> Point2D:
        return self.grid_map.clamp(x, y)

    def is_blocked(self, x: float, y: float, margin: float = 0.0) -> bool:
        return any(obs.contains(x, y, margin=margin) for obs in self.obstacles)

    def has_line_of_sight(self, p1: Point2D, p2: Point2D) -> bool:
        return self.grid_map.has_line_of_sight(p1, p2)

    def zones_at(self, x: float, y: float) -> list[Zone]:
        return [z for z in self.zones if z.contains(x, y)]

    def comm_attenuation_between(self, p1: Point2D, p2: Point2D) -> float:
        """Combined extra packet-loss probability from comm zones crossed by ``p1 -> p2``."""
        survival = 1.0
        for z in self.zones:
            if z.zone_type == ZoneType.COMM_DEAD_ZONE and z.intersects_segment(p1, p2):
                return 1.0
            if z.zone_type == ZoneType.COMM_DEGRADED and z.intersects_segment(p1, p2):
                survival *= 1.0 - z.attenuation
        return 1.0 - survival

    def to_dict(self) -> dict[str, object]:
        return {
            "width": self.width,
            "height": self.height,
            "obstacles": [obs.to_dict() for obs in self.obstacles],
            "zones": [z.to_dict() for z in self.zones],
        }

