"""Heartbeat generation, sequence-gap packet-loss estimation, and IAT tracking."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass(slots=True)
class PeerHeartbeatStats:
    """Sliding heartbeat arrival history for one peer robot."""

    peer_id: str
    last_received_tick: int | None = None
    last_seq_num: int | None = None
    expected_next_seq: int = 0
    received_count: int = 0
    gap_lost_count: int = 0
    inter_arrival_times: deque[int] = field(default_factory=lambda: deque(maxlen=30))
    recent_received_flags: deque[int] = field(default_factory=lambda: deque(maxlen=30))
    ewma_iat: float | None = None
    ewma_dev: float = 0.0
    out_of_order_count: int = 0
    max_observed_delay: int = 0
    missing_seqs: set[int] = field(default_factory=set)

    @property
    def estimated_loss_rate(self) -> float:
        if not self.recent_received_flags:
            return 0.0
        total = len(self.recent_received_flags)
        return 1.0 - (sum(self.recent_received_flags) / total)

    @property
    def sample_count(self) -> int:
        return len(self.inter_arrival_times)


class HeartbeatTracker:
    """Tracks heartbeat histories per peer on a single robot."""

    def __init__(
        self,
        *,
        heartbeat_interval: int = 5,
        window_size: int = 20,
        ewma_alpha: float = 0.2,
        ewma_beta: float = 0.25,
        origin_tick: int = 0,
    ) -> None:
        self.heartbeat_interval = heartbeat_interval
        self.window_size = window_size
        self.ewma_alpha = ewma_alpha
        self.ewma_beta = ewma_beta
        self._origin_tick = origin_tick
        self._peers: dict[str, PeerHeartbeatStats] = {}

    def ensure_peer(self, peer_id: str) -> PeerHeartbeatStats:
        stats = self._peers.get(peer_id)
        if stats is None:
            stats = PeerHeartbeatStats(
                peer_id=peer_id,
                inter_arrival_times=deque(maxlen=self.window_size),
                recent_received_flags=deque(maxlen=max(self.window_size, 20)),
                ewma_iat=float(self.heartbeat_interval),
                ewma_dev=1.0,
            )
            self._peers[peer_id] = stats
        return stats

    def record_heartbeat(
        self,
        peer_id: str,
        *,
        seq_num: int,
        sent_tick: int,
        received_tick: int,
    ) -> PeerHeartbeatStats:
        """Record an arriving heartbeat from ``peer_id``."""
        stats = self.ensure_peer(peer_id)
        delay = max(0, received_tick - sent_tick)
        if delay > stats.max_observed_delay:
            stats.max_observed_delay = delay

        is_late_ooo = stats.expected_next_seq > 0 and seq_num < stats.expected_next_seq

        if not is_late_ooo and stats.last_received_tick is not None:
            iat = max(1, received_tick - stats.last_received_tick)
            stats.inter_arrival_times.append(iat)
            prev_mean = stats.ewma_iat if stats.ewma_iat is not None else float(self.heartbeat_interval)
            diff = abs(float(iat) - prev_mean)
            stats.ewma_iat = (1.0 - self.ewma_alpha) * prev_mean + self.ewma_alpha * float(iat)
            stats.ewma_dev = (1.0 - self.ewma_beta) * stats.ewma_dev + self.ewma_beta * diff

        # Sequence gap estimation (reconciles late out-of-order arrivals without double-counting)
        if stats.last_seq_num is None:
            stats.recent_received_flags.append(1)
            stats.last_seq_num = seq_num
            stats.expected_next_seq = seq_num + 1
        elif seq_num >= stats.expected_next_seq:
            gap = seq_num - stats.expected_next_seq
            if gap > 0:
                max_len = stats.recent_received_flags.maxlen or 30
                capped = min(gap, max_len)
                for _ in range(capped):
                    stats.recent_received_flags.append(0)
                for missing_id in range(stats.expected_next_seq, seq_num):
                    stats.missing_seqs.add(missing_id)
                # Keep missing_seqs bounded to avoid unbounded memory growth over long runs
                if len(stats.missing_seqs) > max_len * 4:
                    oldest = sorted(stats.missing_seqs)[: len(stats.missing_seqs) - max_len * 4]
                    for m_id in oldest:
                        stats.missing_seqs.discard(m_id)
                stats.gap_lost_count += gap
            stats.recent_received_flags.append(1)
            stats.last_seq_num = seq_num
            stats.expected_next_seq = seq_num + 1
        else:
            # Delayed/reordered heartbeat arrived after a newer sequence number
            stats.out_of_order_count += 1
            if seq_num in stats.missing_seqs:
                stats.missing_seqs.discard(seq_num)
                if stats.gap_lost_count > 0:
                    stats.gap_lost_count -= 1
                # Flip one recorded '0' slot to '1' instead of inflating window length
                try:
                    zero_idx = stats.recent_received_flags.index(0)
                    stats.recent_received_flags[zero_idx] = 1
                except ValueError:
                    stats.recent_received_flags.append(1)

        if not is_late_ooo and (stats.last_received_tick is None or received_tick >= stats.last_received_tick):
            stats.last_received_tick = received_tick
        stats.received_count += 1
        return stats

    def get(self, peer_id: str) -> PeerHeartbeatStats | None:
        return self._peers.get(peer_id)

    def all_stats(self) -> dict[str, PeerHeartbeatStats]:
        return dict(self._peers)

    def mean_observed_loss(self) -> float | None:
        """Average loss rate across peers with at least one observed frame, or None."""
        vals = [s.estimated_loss_rate for s in self._peers.values() if s.received_count > 0]
        if not vals:
            return None
        return sum(vals) / len(vals)

    def elapsed_since(self, peer_id: str, current_tick: int) -> int:
        stats = self._peers.get(peer_id)
        if stats is None or stats.last_received_tick is None:
            return max(0, current_tick - self._origin_tick)
        return max(0, current_tick - stats.last_received_tick)

