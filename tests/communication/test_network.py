"""Communication subsystem tests: loss models, latency, reordering, bandwidth, topology, partitions."""

from __future__ import annotations

import numpy as np
import pytest

from resilient.communication.bandwidth import BandwidthLimiter
from resilient.communication.latency import (
    ConstantLatencyModel,
    DistanceBasedLatencyModel,
    HeavyTailLatencyModel,
    UniformLatencyModel,
)
from resilient.communication.message import Message, MessageType
from resilient.communication.network import CommunicationNetwork
from resilient.communication.packet_loss import (
    BernoulliLossModel,
    DistanceBasedLossModel,
    GilbertElliottLossModel,
)
from resilient.core.configuration import CommunicationConfig


@pytest.mark.communication
def test_message_causality_and_payload_isolation() -> None:
    payload = {"nested": [1, 2]}
    m = Message("m0", "r0", None, MessageType.TASK_UPDATE, payload, send_time=10, seq_num=0)
    delivered = m.with_delivery("r1", delivery_time=12)
    payload["nested"].append(99)
    assert delivered.payload["nested"] == [1, 2]
    assert delivered.latency == 2

    with pytest.raises(ValueError, match="cannot precede"):
        Message("m1", "r0", "r1", MessageType.HEARTBEAT, {}, send_time=10, seq_num=1, delivery_time=9)


@pytest.mark.communication
def test_bernoulli_and_gilbert_elliott_statistics() -> None:
    rng = np.random.default_rng(123)
    b = BernoulliLossModel(0.3)
    drops = [b.should_drop("r0", "r1", 10.0, t, rng) for t in range(4000)]
    assert 0.26 < np.mean(drops) < 0.34

    ge = GilbertElliottLossModel(p_gb=0.05, p_bg=0.10, eps_good=0.0, eps_bad=1.0)
    ge_rng = np.random.default_rng(456)
    seq = [int(ge.should_drop("r0", "r1", 10.0, t, ge_rng)) for t in range(6000)]
    # Measure conditional P(drop_t | drop_{t-1}) — bursty channel must strongly exceed marginal!
    marginal = np.mean(seq)
    cond_pairs = [seq[i] for i in range(1, len(seq)) if seq[i - 1] == 1]
    assert np.mean(cond_pairs) > marginal + 0.35


@pytest.mark.communication
def test_distance_loss_and_latency_models() -> None:
    dl = DistanceBasedLossModel(min_range=10.0, max_range=50.0, base_loss=0.05, exponent=2.0)
    assert dl.drop_probability("r0", "r1", 5.0) == pytest.approx(0.05)
    assert dl.drop_probability("r0", "r1", 50.0) == pytest.approx(1.0)
    assert 0.05 < dl.drop_probability("r0", "r1", 30.0) < 1.0

    rng = np.random.default_rng(9)
    assert ConstantLatencyModel(3).sample_delay(10.0, rng) == 3
    delays = [UniformLatencyModel(1, 5).sample_delay(10.0, rng) for _ in range(200)]
    assert min(delays) >= 1 and max(delays) <= 5
    assert DistanceBasedLatencyModel(1, 0.1, 20).sample_delay(50.0, rng) == 6
    spikes = [HeavyTailLatencyModel(1, 0.2, 15, 30).sample_delay(1.0, rng) for _ in range(300)]
    assert 15 in spikes and 1 in spikes


@pytest.mark.communication
def test_bandwidth_priority_preserves_heartbeat() -> None:
    lim = BandwidthLimiter(enabled=True, max_messages_per_tick=1, max_bytes_per_tick=1000, policy="priority")
    low = Message("r0:tu:0", "r0", "r1", MessageType.TASK_UPDATE, {}, send_time=0, seq_num=0)
    hb = Message("r0:hb:1", "r0", "r1", MessageType.HEARTBEAT, {}, send_time=0, seq_num=1)
    allowed, dropped = lim.filter_outbound("r0", [low, hb])
    assert [m.msg_type for m in allowed] == [MessageType.HEARTBEAT]
    assert [m.msg_type for m in dropped] == [MessageType.TASK_UPDATE]


@pytest.mark.communication
def test_network_partitions_range_and_ttl_accounting() -> None:
    cfg = CommunicationConfig(topology="range", comm_range=30.0, loss_model="none", constant_delay=5, min_delay=5, default_msg_ttl=2)
    net = CommunicationNetwork(cfg)
    positions = {"r0": (0.0, 0.0), "r1": (10.0, 0.0), "r2": (80.0, 0.0)}
    net.update_topology(positions)
    net.partitions.set_partition([["r0"], ["r1", "r2"]])

    msg = Message("r0:hb:0", "r0", None, MessageType.HEARTBEAT, {}, send_time=0, seq_num=0)
    net.send_batch("r0", [msg], tick=0, all_robot_ids=["r0", "r1", "r2"], failed_ids=frozenset())
    assert net.stats.lost_partition == 2

    net.partitions.heal_partition()
    msg2 = Message("r0:hb:1", "r0", None, MessageType.HEARTBEAT, {}, send_time=1, seq_num=1)
    net.send_batch("r0", [msg2], tick=1, all_robot_ids=["r0", "r1", "r2"], failed_ids=frozenset())
    # r2 is out of range (dist=80 > 30); r1 enters queue with delay 5 > ttl 2
    assert net.stats.lost_range == 1
    delivered = net.deliver_due(6)
    assert delivered == 0
    assert net.stats.lost_ttl == 1
    assert net.stats.total_sent == 4

