"""Shared consensus primitives including exact CBBA Table I resolution rules."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

ConsensusAction = Literal["UPDATE", "RESET", "LEAVE"]

TIE_EPS = 1e-9


def _bid_beats(bid_a: float, agent_a: str, bid_b: float, agent_b: str | None) -> bool:
    """Return True if ``(bid_a, agent_a)`` strictly outranks ``(bid_b, agent_b)``.

    Uses exact bid comparison with deterministic lexicographically-smaller
    ``robot_id`` tie-breaking when bids match within ``TIE_EPS``.
    """
    if agent_b is None:
        return True
    if bid_a > bid_b + TIE_EPS:
        return True
    if abs(bid_a - bid_b) <= TIE_EPS:
        return agent_a < agent_b
    return False


def apply_cbba_table_1_rule(
    *,
    receiver_id: str,
    sender_id: str,
    z_kj: str | None,
    y_kj: float,
    z_ij: str | None,
    y_ij: float,
    s_k: dict[str, int],
    s_i: dict[str, int],
) -> ConsensusAction:
    """Exact conflict-resolution action from Table I of Choi, Brunet & How (2009).

    Parameters correspond directly to the paper:
    - ``i`` = ``receiver_id``
    - ``k`` = ``sender_id``
    - ``z_kj, y_kj`` = sender's believed winner and winning bid for task ``j``
    - ``z_ij, y_ij`` = receiver's believed winner and winning bid for task ``j``
    - ``s_k, s_i`` = sender and receiver timestamp vectors (default -1 if unseen)
    """
    i = receiver_id
    k = sender_id

    def sk(m: str) -> int:
        return s_k.get(m, -1)

    def si(m: str) -> int:
        return s_i.get(m, -1)

    # Row group 1: Sender thinks z_kj == k
    if z_kj == k:
        if z_ij == i:
            return "UPDATE" if _bid_beats(y_kj, k, y_ij, i) else "LEAVE"
        if z_ij == k:
            return "UPDATE"
        if z_ij is None:
            return "UPDATE"
        m = z_ij  # m not in {i, k}
        if sk(m) > si(m) or _bid_beats(y_kj, k, y_ij, m):
            return "UPDATE"
        return "LEAVE"

    # Row group 2: Sender thinks z_kj == i
    if z_kj == i:
        if z_ij == i:
            return "LEAVE"
        if z_ij == k:
            return "RESET"
        if z_ij is None:
            return "LEAVE"
        m = z_ij
        return "RESET" if sk(m) > si(m) else "LEAVE"

    # Row group 3: Sender thinks z_kj is None
    if z_kj is None:
        if z_ij == i:
            return "LEAVE"
        if z_ij == k:
            return "UPDATE"
        if z_ij is None:
            return "LEAVE"
        m = z_ij
        return "UPDATE" if sk(m) > si(m) else "LEAVE"

    # Row group 4: Sender thinks z_kj == m where m not in {i, k}
    m = z_kj
    if z_ij == i:
        if sk(m) > si(m) and _bid_beats(y_kj, m, y_ij, i):
            return "UPDATE"
        return "LEAVE"
    if z_ij == k:
        return "UPDATE" if sk(m) > si(m) else "RESET"
    if z_ij == m:
        return "UPDATE" if sk(m) > si(m) else "LEAVE"
    if z_ij is None:
        return "UPDATE" if sk(m) > si(m) else "LEAVE"
    n = z_ij  # n not in {i, k, m}
    if sk(m) > si(m) and sk(n) > si(n):
        return "UPDATE"
    if sk(m) > si(m) and _bid_beats(y_kj, m, y_ij, n):
        return "UPDATE"
    if sk(n) > si(n) and si(m) > sk(m):
        return "RESET"
    return "LEAVE"


@dataclass(slots=True)
class ConsensusState:
    """Shared CBBA-style consensus vectors for a single agent."""

    agent_id: str
    winning_bids: dict[str, float] = field(default_factory=dict)
    winning_agents: dict[str, str | None] = field(default_factory=dict)
    timestamps: dict[str, int] = field(default_factory=dict)
    completed_tasks: dict[str, tuple[str, int]] = field(default_factory=dict)  # task_id -> (by, tick)
    task_epochs: dict[str, int] = field(default_factory=dict)

    def ensure_task(self, task_id: str) -> None:
        self.winning_bids.setdefault(task_id, 0.0)
        self.winning_agents.setdefault(task_id, None)
        self.task_epochs.setdefault(task_id, 0)

    def clear_task_bid(self, task_id: str) -> None:
        self.winning_bids[task_id] = 0.0
        self.winning_agents[task_id] = None

    def merge_completed(self, incoming: dict[str, tuple[str, int]]) -> list[str]:
        newly_completed: list[str] = []
        for tid, (by, tick) in incoming.items():
            existing = self.completed_tasks.get(tid)
            if existing is None or (tick, by) < (existing[1], existing[0]):
                self.completed_tasks[tid] = (by, tick)
                self.winning_bids[tid] = 0.0
                self.winning_agents[tid] = by
                newly_completed.append(tid)
        return newly_completed

    def update_timestamps(self, sender_id: str, sender_timestamps: dict[str, int], msg_tick: int) -> None:
        self.timestamps[sender_id] = max(self.timestamps.get(sender_id, -1), msg_tick)
        for peer_id, ts in sender_timestamps.items():
            if peer_id == self.agent_id:
                continue
            if ts > self.timestamps.get(peer_id, -1):
                self.timestamps[peer_id] = ts

