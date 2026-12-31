"""Unified communication network simulator enforcing isolation, loss, delay, and bandwidth."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from resilient.communication.bandwidth import BandwidthLimiter
from resilient.communication.latency import (
    ClippedNormalLatencyModel,
    ConstantLatencyModel,
    DistanceBasedLatencyModel,
    HeavyTailLatencyModel,
    LatencyModel,
    UniformLatencyModel,
)
from resilient.communication.message import Message
from resilient.communication.message_queue import MessageQueue
from resilient.communication.packet_loss import (
    BernoulliLossModel,
    DistanceBasedLossModel,
    GilbertElliottLossModel,
    NoLossModel,
    PacketLossModel,
)
from resilient.communication.partitions import PartitionManager
from resilient.communication.topology import TopologyModel
from resilient.core.configuration import CommunicationConfig
from resilient.environment.map import euclidean_distance
from resilient.environment.obstacles import Point2D
from resilient.environment.world import World


@dataclass(slots=True)
class NetworkStats:
    """Ground-truth communication counters (NEVER exposed directly to agents)."""

    total_sent: int = 0  # hop-level transmission attempts (attempted_pair_hops)
    total_delivered: int = 0
    lost_sender_failed: int = 0
    lost_receiver_failed: int = 0
    lost_receiver_failed_at_send: int = 0
    lost_receiver_failed_at_delivery: int = 0
    lost_partition: int = 0
    lost_partition_at_send: int = 0
    lost_partition_at_delivery: int = 0
    lost_range: int = 0
    lost_bandwidth: int = 0
    lost_channel: int = 0
    lost_ttl: int = 0
    # Logical outbound radio frames (post failed-sender & self-unicast filtering)
    radio_tx_count: int = 0
    radio_tx_allowed: int = 0
    radio_tx_bw_dropped: int = 0
    radio_tx_bytes: int = 0
    radio_tx_allowed_bytes: int = 0
    radio_tx_bw_dropped_bytes: int = 0
    enqueued_pair_hops: int = 0
    bytes_sent: int = 0
    bytes_delivered: int = 0
    latencies: list[int] = field(default_factory=list)
    sent_by_type: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    delivered_by_type: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    out_of_order_deliveries: int = 0
    _last_delivery_meta: dict[tuple[str, str], tuple[int, int, int]] = field(default_factory=dict)

    @property
    def unreachable_at_send(self) -> int:
        return (
            self.lost_sender_failed
            + self.lost_receiver_failed_at_send
            + self.lost_partition_at_send
            + self.lost_range
        )

    @property
    def unreachable_attempts(self) -> int:
        return (
            self.unreachable_at_send
            + self.lost_receiver_failed_at_delivery
            + self.lost_partition_at_delivery
        )

    @property
    def total_lost(self) -> int:
        return (
            self.lost_sender_failed
            + self.lost_receiver_failed
            + self.lost_partition
            + self.lost_range
            + self.lost_bandwidth
            + self.lost_channel
            + self.lost_ttl
        )

    @property
    def delivery_ratio(self) -> float | None:
        if self.total_sent == 0:
            return None
        return self.total_delivered / self.total_sent

    @property
    def avg_latency(self) -> float | None:
        if not self.latencies:
            return None
        return float(np.mean(self.latencies))

    @property
    def p95_latency(self) -> float | None:
        if not self.latencies:
            return None
        return float(np.percentile(self.latencies, 95))

    def to_dict(self) -> dict[str, object]:
        return {
            "total_sent": self.total_sent,
            "total_delivered": self.total_delivered,
            "total_lost": self.total_lost,
            "lost_sender_failed": self.lost_sender_failed,
            "lost_receiver_failed": self.lost_receiver_failed,
            "lost_receiver_failed_at_send": self.lost_receiver_failed_at_send,
            "lost_receiver_failed_at_delivery": self.lost_receiver_failed_at_delivery,
            "lost_partition": self.lost_partition,
            "lost_partition_at_send": self.lost_partition_at_send,
            "lost_partition_at_delivery": self.lost_partition_at_delivery,
            "lost_range": self.lost_range,
            "lost_bandwidth": self.lost_bandwidth,
            "lost_channel": self.lost_channel,
            "lost_ttl": self.lost_ttl,
            "unreachable_at_send": self.unreachable_at_send,
            "unreachable_attempts": self.unreachable_attempts,
            "radio_tx_count": self.radio_tx_count,
            "radio_tx_allowed": self.radio_tx_allowed,
            "radio_tx_bw_dropped": self.radio_tx_bw_dropped,
            "radio_tx_bytes": self.radio_tx_bytes,
            "radio_tx_allowed_bytes": self.radio_tx_allowed_bytes,
            "radio_tx_bw_dropped_bytes": self.radio_tx_bw_dropped_bytes,
            "enqueued_pair_hops": self.enqueued_pair_hops,
            "bytes_sent": self.bytes_sent,
            "bytes_delivered": self.bytes_delivered,
            "delivery_ratio": self.delivery_ratio,
            "avg_latency": self.avg_latency,
            "p95_latency": self.p95_latency,
            "out_of_order_deliveries": self.out_of_order_deliveries,
            "sent_by_type": dict(self.sent_by_type),
            "delivered_by_type": dict(self.delivered_by_type),
        }


def build_loss_model(cfg: CommunicationConfig) -> PacketLossModel:
    if cfg.loss_model == "none":
        return NoLossModel()
    if cfg.loss_model == "bernoulli":
        return BernoulliLossModel(cfg.bernoulli_loss)
    if cfg.loss_model == "gilbert_elliott":
        return GilbertElliottLossModel(
            p_gb=cfg.ge_p_gb,
            p_bg=cfg.ge_p_bg,
            eps_good=cfg.ge_eps_good,
            eps_bad=cfg.ge_eps_bad,
        )
    if cfg.loss_model == "distance":
        return DistanceBasedLossModel(
            min_range=cfg.distance_min_range,
            max_range=cfg.distance_max_range,
            base_loss=cfg.distance_base_loss,
            exponent=cfg.distance_exponent,
        )
    raise ValueError(f"Unsupported loss model: {cfg.loss_model}")


def build_latency_model(cfg: CommunicationConfig) -> LatencyModel:
    if cfg.latency_model == "constant":
        return ConstantLatencyModel(max(cfg.min_delay, cfg.constant_delay))
    if cfg.latency_model == "uniform":
        return UniformLatencyModel(max(cfg.min_delay, cfg.uniform_low), max(cfg.min_delay, cfg.uniform_high))
    if cfg.latency_model == "normal":
        return ClippedNormalLatencyModel(
            mean=cfg.normal_mean,
            std=cfg.normal_std,
            min_delay=cfg.min_delay,
            max_delay=cfg.max_delay,
        )
    if cfg.latency_model == "distance":
        return DistanceBasedLatencyModel(
            base_delay=cfg.min_delay,
            scale_per_unit=cfg.distance_latency_scale,
            max_delay=cfg.max_delay,
        )
    if cfg.latency_model == "heavy_tail":
        return HeavyTailLatencyModel(
            base_delay=cfg.min_delay,
            spike_prob=cfg.heavy_tail_prob,
            spike_delay=cfg.heavy_tail_delay,
            max_delay=cfg.max_delay,
        )
    raise ValueError(f"Unsupported latency model: {cfg.latency_model}")


class CommunicationNetwork:
    """Message-passing network connecting robots without exposing shared mutable state."""

    def __init__(
        self,
        config: CommunicationConfig,
        *,
        loss_rng: np.random.Generator | None = None,
        latency_rng: np.random.Generator | None = None,
        loss_model: PacketLossModel | None = None,
        latency_model: LatencyModel | None = None,
    ) -> None:
        self.config = config
        self.loss_rng = loss_rng if loss_rng is not None else np.random.default_rng(1)
        self.latency_rng = latency_rng if latency_rng is not None else np.random.default_rng(2)
        self.loss_model: PacketLossModel = loss_model if loss_model is not None else build_loss_model(config)
        self.latency_model: LatencyModel = (
            latency_model if latency_model is not None else build_latency_model(config)
        )
        self.bandwidth = BandwidthLimiter(
            enabled=config.bandwidth_enabled,
            max_messages_per_tick=config.max_messages_per_tick,
            max_bytes_per_tick=config.max_bytes_per_tick,
            policy=config.bandwidth_policy,
        )
        self.topology = TopologyModel(
            mode=config.topology,
            comm_range=config.comm_range,
            k_neighbors=config.k_neighbors,
            block_by_obstacles=config.block_by_obstacles,
        )
        self.partitions = PartitionManager()
        self.queue = MessageQueue()
        self.stats = NetworkStats()
        self._last_positions: dict[str, Point2D] = {}
        self._last_failed: frozenset[str] = frozenset()
        self._last_world: World | None = None
        self._hop_counter: int = 0

    def set_packet_loss(self, prob: float) -> None:
        """Dynamically switch to a Bernoulli loss probability (used by scheduled events)."""
        self.loss_model = BernoulliLossModel(prob)

    def update_topology(
        self,
        positions: dict[str, Point2D],
        *,
        world: World | None = None,
        failed_ids: frozenset[str] = frozenset(),
    ) -> None:
        self._last_positions = dict(positions)
        self._last_failed = failed_ids
        self._last_world = world
        self.topology.update(positions, world=world, failed_ids=failed_ids)
        self.bandwidth.begin_tick()

    def active_edges(self) -> list[tuple[str, str, float]]:
        """Return currently active non-partitioned edges ``(u, v, distance)`` for visualization."""
        edges: list[tuple[str, str, float]] = []
        for u, v, data in self.topology.graph.edges(data=True):
            if self.partitions.can_communicate(u, v):
                edges.append((u, v, float(data.get("distance", 0.0))))
        return edges

    def connected_components(self) -> list[list[str]]:
        """Return effective connected components accounting for both topology and partitions."""
        import networkx as nx

        eff = nx.Graph()
        for node in self.topology.graph.nodes:
            eff.add_node(node)
        for u, v in self.topology.graph.edges:
            if self.partitions.can_communicate(u, v):
                eff.add_edge(u, v)
        return [sorted(c) for c in nx.connected_components(eff)]

    def send_batch(
        self,
        sender_id: str,
        messages: list[Message],
        *,
        tick: int,
        all_robot_ids: list[str],
        failed_ids: frozenset[str],
    ) -> None:
        """Transmit a robot's outbound batch through bandwidth, partition, range, loss, and latency."""
        if not messages:
            return
        # Failed senders cannot transmit on the radio medium and self-unicast is invalid;
        # filter both BEFORE bandwidth accounting so budgets and radio_tx counts stay exact.
        if sender_id in failed_ids:
            return
        outbound = [m for m in messages if m.receiver_id != sender_id]
        if not outbound:
            return

        # Radio broadcast transmits once on medium, so filter outbound logical frames first.
        allowed, bw_dropped = self.bandwidth.filter_outbound(sender_id, outbound)
        self.stats.radio_tx_count += len(outbound)
        self.stats.radio_tx_allowed += len(allowed)
        self.stats.radio_tx_bw_dropped += len(bw_dropped)
        allowed_bytes = sum(m.byte_size for m in allowed)
        dropped_bytes = sum(m.byte_size for m in bw_dropped)
        self.stats.radio_tx_bytes += allowed_bytes + dropped_bytes
        self.stats.radio_tx_allowed_bytes += allowed_bytes
        self.stats.radio_tx_bw_dropped_bytes += dropped_bytes

        for msg in bw_dropped:
            receivers = (
                [msg.receiver_id]
                if msg.receiver_id is not None
                else [rid for rid in all_robot_ids if rid != sender_id]
            )
            for _ in receivers:
                self.stats.total_sent += 1
                self.stats.bytes_sent += msg.byte_size
                self.stats.sent_by_type[msg.msg_type.value] += 1
                self.stats.lost_bandwidth += 1

        for msg in allowed:
            targets = (
                [msg.receiver_id]
                if msg.receiver_id is not None
                else [rid for rid in all_robot_ids if rid != sender_id]
            )
            ttl = msg.ttl if msg.ttl is not None else self.config.default_msg_ttl
            for target_id in targets:
                if target_id == sender_id:
                    continue
                self.stats.total_sent += 1
                self.stats.bytes_sent += msg.byte_size
                self.stats.sent_by_type[msg.msg_type.value] += 1

                if target_id in failed_ids:
                    self.stats.lost_receiver_failed += 1
                    self.stats.lost_receiver_failed_at_send += 1
                    continue
                if not self.partitions.can_communicate(sender_id, target_id):
                    self.stats.lost_partition += 1
                    self.stats.lost_partition_at_send += 1
                    continue
                if not self.topology.are_connected(sender_id, target_id):
                    self.stats.lost_range += 1
                    continue

                p_s = self._last_positions.get(sender_id, (0.0, 0.0))
                p_r = self._last_positions.get(target_id, (0.0, 0.0))
                dist = euclidean_distance(p_s, p_r)

                # Zone-based degraded comm attenuation (additive independent failure chance)
                zone_loss = 0.0
                if self._last_world is not None:
                    zone_loss = self._last_world.comm_attenuation_between(p_s, p_r)

                channel_drop = self.loss_model.should_drop(
                    sender_id, target_id, dist, tick, self.loss_rng
                )
                zone_drop = zone_loss > 0.0 and bool(self.loss_rng.random() < zone_loss)
                if channel_drop or zone_drop:
                    self.stats.lost_channel += 1
                    continue

                delay = self.latency_model.sample_delay(dist, self.latency_rng)
                delay = max(self.config.min_delay, delay)
                delivery_time = tick + delay
                self._hop_counter += 1
                hop_msg = msg.with_delivery(
                    receiver_id=target_id,
                    delivery_time=delivery_time,
                    msg_id=f"{msg.msg_id}->{target_id}#{self._hop_counter}",
                )
                if ttl is not None and hop_msg.ttl is None:
                    hop_msg = Message(
                        msg_id=hop_msg.msg_id,
                        sender_id=hop_msg.sender_id,
                        receiver_id=hop_msg.receiver_id,
                        msg_type=hop_msg.msg_type,
                        payload=hop_msg.payload,
                        send_time=hop_msg.send_time,
                        seq_num=hop_msg.seq_num,
                        size_bytes=hop_msg.byte_size,
                        epoch=hop_msg.epoch,
                        ttl=ttl,
                        delivery_time=hop_msg.delivery_time,
                        metadata=hop_msg.metadata,
                    )
                self.queue.enqueue(hop_msg)
                self.stats.enqueued_pair_hops += 1

    def deliver_due(self, current_tick: int, *, failed_ids: frozenset[str] = frozenset()) -> int:
        """Deliver all messages due at or before ``current_tick`` into receiver inboxes."""
        prev_expired = self.queue.expired_ttl_count
        due = self.queue.pop_due(current_tick)
        self.stats.lost_ttl += self.queue.expired_ttl_count - prev_expired

        delivered_count = 0
        for msg in due:
            assert msg.receiver_id is not None
            if msg.receiver_id in failed_ids:
                self.stats.lost_receiver_failed += 1
                self.stats.lost_receiver_failed_at_delivery += 1
                continue
            if not self.partitions.can_communicate(msg.sender_id, msg.receiver_id):
                self.stats.lost_partition += 1
                self.stats.lost_partition_at_delivery += 1
                continue
            self.queue.deposit_inbox(msg)
            self.stats.total_delivered += 1
            self.stats.bytes_delivered += msg.byte_size
            self.stats.delivered_by_type[msg.msg_type.value] += 1
            lat = msg.latency if msg.latency is not None else 0
            self.stats.latencies.append(lat)
            key = (msg.sender_id, msg.receiver_id)
            deliv_tick = msg.delivery_time if msg.delivery_time is not None else current_tick
            prev_meta = self.stats._last_delivery_meta.get(key)
            if prev_meta is not None:
                prev_seq, prev_send, prev_deliv = prev_meta
                if msg.seq_num < prev_seq and (msg.send_time != prev_send or deliv_tick > prev_deliv):
                    self.stats.out_of_order_deliveries += 1
                else:
                    self.stats._last_delivery_meta[key] = (
                        max(prev_seq, msg.seq_num),
                        max(prev_send, msg.send_time),
                        max(prev_deliv, deliv_tick),
                    )
            else:
                self.stats._last_delivery_meta[key] = (msg.seq_num, msg.send_time, deliv_tick)
            delivered_count += 1
        return delivered_count

    def drain_inbox(self, robot_id: str) -> list[Message]:
        return self.queue.drain_inbox(robot_id)

    def reset(self) -> None:
        self.queue.clear()
        self.partitions.reset()
        self.loss_model.reset()
        self.bandwidth.begin_tick()
        self.stats = NetworkStats()
        self._last_positions.clear()
        self._last_failed = frozenset()
        self._hop_counter = 0

