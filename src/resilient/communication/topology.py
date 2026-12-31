"""Dynamic communication topology graph backed by NetworkX."""

from __future__ import annotations

import networkx as nx

from resilient.environment.map import euclidean_distance
from resilient.environment.obstacles import Point2D
from resilient.environment.world import World


class TopologyModel:
    """Computes connectivity graphs between active robots."""

    def __init__(
        self,
        mode: str = "full",
        *,
        comm_range: float = 60.0,
        k_neighbors: int = 3,
        block_by_obstacles: bool = False,
    ) -> None:
        if mode not in {"full", "range", "k_nearest", "ring"}:
            raise ValueError(f"Unsupported topology mode: {mode}")
        self.mode = mode
        self.comm_range = float(comm_range)
        self.k_neighbors = int(k_neighbors)
        self.block_by_obstacles = block_by_obstacles
        self.graph: nx.Graph = nx.Graph()

    def update(
        self,
        positions: dict[str, Point2D],
        *,
        world: World | None = None,
        failed_ids: frozenset[str] = frozenset(),
    ) -> nx.Graph:
        """Rebuild the undirected connectivity graph from current robot positions."""
        g = nx.Graph()
        alive_ids = sorted(rid for rid in positions if rid not in failed_ids)
        for rid in alive_ids:
            g.add_node(rid, pos=positions[rid])

        if len(alive_ids) <= 1:
            self.graph = g
            return g

        def _can_link(u: str, v: str) -> tuple[bool, float]:
            dist = euclidean_distance(positions[u], positions[v])
            if (
                self.block_by_obstacles
                and world is not None
                and not world.has_line_of_sight(positions[u], positions[v])
            ):
                return (False, dist)
            if world is not None and world.comm_attenuation_between(positions[u], positions[v]) >= 1.0:
                return (False, dist)
            return (True, dist)

        if self.mode == "full":
            for i, u in enumerate(alive_ids):
                for v in alive_ids[i + 1 :]:
                    ok, dist = _can_link(u, v)
                    if ok:
                        g.add_edge(u, v, distance=dist)
        elif self.mode == "range":
            for i, u in enumerate(alive_ids):
                for v in alive_ids[i + 1 :]:
                    ok, dist = _can_link(u, v)
                    if ok and dist <= self.comm_range:
                        g.add_edge(u, v, distance=dist)
        elif self.mode == "k_nearest":
            for u in alive_ids:
                candidates: list[tuple[float, str]] = []
                for v in alive_ids:
                    if v == u:
                        continue
                    ok, dist = _can_link(u, v)
                    if ok:
                        candidates.append((dist, v))
                candidates.sort(key=lambda pair: (pair[0], pair[1]))
                for dist, v in candidates[: self.k_neighbors]:
                    g.add_edge(u, v, distance=dist)
        elif self.mode == "ring":
            n = len(alive_ids)
            for i in range(n):
                u = alive_ids[i]
                v = alive_ids[(i + 1) % n]
                if u != v:
                    ok, dist = _can_link(u, v)
                    if ok:
                        g.add_edge(u, v, distance=dist)

        self.graph = g
        return g

    def connected_components(self) -> list[list[str]]:
        return [sorted(comp) for comp in nx.connected_components(self.graph)]

    def neighbors_of(self, robot_id: str) -> list[str]:
        if robot_id not in self.graph:
            return []
        return sorted(self.graph.neighbors(robot_id))

    def are_connected(self, u: str, v: str) -> bool:
        return bool(self.graph.has_edge(u, v))

    def diameter(self) -> int | None:
        if self.graph.number_of_nodes() == 0:
            return 0
        if self.graph.number_of_nodes() == 1:
            return 0
        if not nx.is_connected(self.graph):
            return None
        return int(nx.diameter(self.graph))

