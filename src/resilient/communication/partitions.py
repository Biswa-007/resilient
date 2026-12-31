"""Network partition and single-robot communication isolation manager."""

from __future__ import annotations

from collections.abc import Iterable


class PartitionManager:
    """Enforces group partitions and isolated-robot blackouts."""

    def __init__(self) -> None:
        self._group_map: dict[str, int] = {}
        self._isolated: set[str] = set()
        self.partition_active: bool = False

    def set_partition(
        self, groups: Iterable[Iterable[str]], *, total_robots: int | None = None
    ) -> None:
        """Split robots into mutually disconnected groups (rejects overlapping membership)."""
        new_map: dict[str, int] = {}
        for gid, group in enumerate(groups):
            for rid in group:
                if rid in new_map and new_map[rid] != gid:
                    raise ValueError(
                        f"Robot {rid!r} appears in multiple partition groups ({new_map[rid]} and {gid})"
                    )
                new_map[rid] = gid
        self._group_map = new_map
        distinct_groups = len({g for g in self._group_map.values()})
        implicit_outside = (
            total_robots is not None and 0 < len(self._group_map) < total_robots
        )
        self.partition_active = distinct_groups > 1 or implicit_outside

    def heal_partition(self) -> None:
        """Restore inter-group connectivity (leaves individual isolations unchanged)."""
        self._group_map.clear()
        self.partition_active = False

    def isolate(self, robot_id: str) -> None:
        """Block all inbound and outbound traffic for ``robot_id``."""
        self._isolated.add(robot_id)

    def reconnect(self, robot_id: str) -> None:
        """Restore traffic for ``robot_id``."""
        self._isolated.discard(robot_id)

    def is_isolated(self, robot_id: str) -> bool:
        return robot_id in self._isolated

    @property
    def isolated_robots(self) -> frozenset[str]:
        return frozenset(self._isolated)

    def groups(self) -> list[list[str]]:
        if not self._group_map:
            return []
        buckets: dict[int, list[str]] = {}
        for rid, gid in self._group_map.items():
            buckets.setdefault(gid, []).append(rid)
        return [sorted(buckets[gid]) for gid in sorted(buckets)]

    def can_communicate(self, sender_id: str, receiver_id: str) -> bool:
        """Return False if either node is isolated or they lie in different partition groups."""
        if sender_id in self._isolated or receiver_id in self._isolated:
            return False
        if not self._group_map:
            return True
        g_s = self._group_map.get(sender_id)
        g_r = self._group_map.get(receiver_id)
        if g_s is None or g_r is None:
            # Robots not explicitly placed in a group are treated as unreachable from partitioned groups.
            return g_s == g_r
        return g_s == g_r

    def reset(self) -> None:
        self._group_map.clear()
        self._isolated.clear()
        self.partition_active = False

