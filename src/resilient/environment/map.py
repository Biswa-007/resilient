"""Lightweight 2D spatial map and obstacle-aware steering utilities."""

from __future__ import annotations

import heapq
import math
from collections.abc import Sequence

import numpy as np

from resilient.environment.obstacles import Obstacle, Point2D


def euclidean_distance(p1: Point2D, p2: Point2D) -> float:
    """Compute Euclidean distance between two 2D points."""
    return math.hypot(p2[0] - p1[0], p2[1] - p1[1])


class GridMap:
    """2D occupancy grid backing lightweight CPU A* routing around obstacles."""

    def __init__(
        self,
        width: float,
        height: float,
        resolution: float = 2.0,
        obstacles: Sequence[Obstacle] = (),
        clearance: float = 0.5,
    ) -> None:
        if width <= 0.0 or height <= 0.0 or resolution <= 0.0:
            raise ValueError("GridMap width, height, and resolution must be > 0")
        self.width = float(width)
        self.height = float(height)
        self.resolution = float(resolution)
        self.cols = max(1, math.ceil(width / resolution))
        self.rows = max(1, math.ceil(height / resolution))
        self.obstacles = tuple(obstacles)
        self.occupied = np.zeros((self.rows, self.cols), dtype=bool)
        if self.obstacles:
            half = self.resolution * 0.5
            for r in range(self.rows):
                cy = (r + 0.5) * self.resolution
                y0, y1 = cy - half, cy + half
                for c in range(self.cols):
                    cx = (c + 0.5) * self.resolution
                    x0, x1 = cx - half, cx + half
                    if any(
                        obs.contains(cx, cy, margin=clearance)
                        or obs.intersects_segment((x0, cy), (x1, cy))
                        or obs.intersects_segment((cx, y0), (cx, y1))
                        for obs in self.obstacles
                    ):
                        self.occupied[r, c] = True

    def clamp(self, x: float, y: float) -> Point2D:
        """Clamp coordinates into world bounds."""
        return (
            max(0.0, min(self.width, float(x))),
            max(0.0, min(self.height, float(y))),
        )

    def has_line_of_sight(self, p1: Point2D, p2: Point2D) -> bool:
        """Return True iff the straight segment ``p1 -> p2`` hits no obstacles."""
        return not any(obs.intersects_segment(p1, p2) for obs in self.obstacles)

    def _to_cell(self, p: Point2D) -> tuple[int, int]:
        cx = max(0, min(self.cols - 1, int(p[0] / self.resolution)))
        cy = max(0, min(self.rows - 1, int(p[1] / self.resolution)))
        return (cy, cx)

    def _to_world(self, cell: tuple[int, int]) -> Point2D:
        r, c = cell
        return (
            min(self.width, (c + 0.5) * self.resolution),
            min(self.height, (r + 0.5) * self.resolution),
        )

    def find_path(self, start: Point2D, goal: Point2D) -> list[Point2D]:
        """Find a lightweight obstacle-free waypoint path from ``start`` to ``goal``."""
        s = self.clamp(*start)
        g = self.clamp(*goal)
        if not self.obstacles or self.has_line_of_sight(s, g):
            return [g]

        start_cell = self._to_cell(s)
        goal_cell = self._to_cell(g)
        if start_cell == goal_cell:
            return [g]

        open_heap: list[tuple[float, int, tuple[int, int]]] = []
        tie = 0
        heapq.heappush(open_heap, (0.0, tie, start_cell))
        came_from: dict[tuple[int, int], tuple[int, int]] = {}
        g_score: dict[tuple[int, int], float] = {start_cell: 0.0}
        neighbors = (
            (-1, 0, 1.0),
            (1, 0, 1.0),
            (0, -1, 1.0),
            (0, 1, 1.0),
            (-1, -1, math.sqrt(2.0)),
            (-1, 1, math.sqrt(2.0)),
            (1, -1, math.sqrt(2.0)),
            (1, 1, math.sqrt(2.0)),
        )
        goal_r, goal_c = goal_cell
        max_expansions = self.rows * self.cols
        expanded = 0

        while open_heap and expanded < max_expansions:
            _, _, current = heapq.heappop(open_heap)
            expanded += 1
            if current == goal_cell:
                rev_path: list[Point2D] = [g]
                node = current
                while node in came_from:
                    node = came_from[node]
                    if node != start_cell:
                        rev_path.append(self._to_world(node))
                rev_path.reverse()
                return rev_path

            cr, cc = current
            cur_g = g_score[current]
            for dr, dc, step_cost in neighbors:
                nr, nc = cr + dr, cc + dc
                if not (0 <= nr < self.rows and 0 <= nc < self.cols):
                    continue
                if self.occupied[nr, nc] and (nr, nc) != goal_cell:
                    continue
                # Prevent diagonal corner-cutting across occupied orthogonal neighbors
                if dr != 0 and dc != 0 and (self.occupied[cr + dr, cc] or self.occupied[cr, cc + dc]):
                    continue
                nxt = (nr, nc)
                tentative_g = cur_g + step_cost
                if tentative_g < g_score.get(nxt, math.inf):
                    came_from[nxt] = current
                    g_score[nxt] = tentative_g
                    h = math.hypot(goal_r - nr, goal_c - nc)
                    tie += 1
                    heapq.heappush(open_heap, (tentative_g + h, tie, nxt))

        # Fallback if completely enclosed: direct goal clamped
        return [g]

    def step_toward(
        self,
        start: Point2D,
        goal: Point2D,
        max_step: float,
    ) -> Point2D:
        """Advance from ``start`` toward ``goal`` by at most ``max_step`` units."""
        if max_step <= 0.0:
            return self.clamp(*start)
        if not self.obstacles or self.has_line_of_sight(start, goal):
            dist = euclidean_distance(start, goal)
            if dist <= max_step:
                return self.clamp(*goal)
            ratio = max_step / dist
            return self.clamp(
                start[0] + (goal[0] - start[0]) * ratio,
                start[1] + (goal[1] - start[1]) * ratio,
            )

        waypoints = self.find_path(start, goal)
        target = waypoints[0]
        dist = euclidean_distance(start, target)
        if dist <= 1e-9:
            return self.clamp(*goal)
        ratio = min(1.0, max_step / dist)
        nxt = self.clamp(
            start[0] + (target[0] - start[0]) * ratio,
            start[1] + (target[1] - start[1]) * ratio,
        )
        if not self.has_line_of_sight(start, nxt) or any(
            obs.contains(nxt[0], nxt[1]) for obs in self.obstacles
        ):
            return self.clamp(*start)
        return nxt

