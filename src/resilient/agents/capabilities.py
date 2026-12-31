"""Robot capability definitions and matching utilities."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum


class Capability(StrEnum):
    """Standard robot/task capability tags (arbitrary strings are also permitted)."""

    SURVEY = "survey"
    MANIPULATE = "manipulate"
    TRANSPORT = "transport"
    RELAY = "relay"
    INSPECT = "inspect"
    EXCAVATE = "excavate"


def has_required_capabilities(
    robot_capabilities: frozenset[str] | set[str],
    required_capabilities: Iterable[str],
) -> bool:
    """Return True iff ``robot_capabilities`` covers every required capability."""
    req = frozenset(required_capabilities)
    if not req:
        return True
    return req.issubset(robot_capabilities)


def capability_efficiency(
    robot_capabilities: frozenset[str] | set[str],
    required_capabilities: Iterable[str],
    specialist_bonus: float = 0.0,
) -> float:
    """Compute execution efficiency multiplier (>= 1.0) or 0.0 if incapable."""
    req = frozenset(required_capabilities)
    if not req.issubset(robot_capabilities):
        return 0.0
    extra = max(0, len(robot_capabilities) - len(req))
    # Optional tiny bonus for excess specialization when configured (default 0.0)
    return 1.0 + specialist_bonus * extra

