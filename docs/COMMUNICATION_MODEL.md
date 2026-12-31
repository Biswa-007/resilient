# Communication Network Model

RESILIENT isolates all inter-agent communication inside `resilient.communication`. Robots never inspect or mutate each other's state directly.

## 1. Message Semantics

Every message is an immutable `Message` object carrying:
- `msg_id` (unique deterministic ID)
- `sender_id`, `receiver_id` (`None` = broadcast to all currently reachable neighbors)
- `msg_type` (`HEARTBEAT`, `CBBA_CONSENSUS`, `GREEDY_CLAIM`, `TASK_UPDATE`, `TASK_COMPLETED`, `FAILURE_VOTE`, `LEASE_RENEW`, `HANDOFF_REQUEST`, `HANDOFF_ACK`, `RECONCILE_SYNC`, `RECONCILE_ACK`)
- `payload` (read-only/copied dict; mutated payload leaks are prevented via copy on send/receive)
- `send_time` (integer tick when sent)
- `seq_num` (monotonic per-sender sequence number for loss estimation via gaps)
- `size_bytes` (used for bandwidth accounting and overhead metrics)
- `epoch` (task/protocol epoch when relevant)
- `ttl` (optional time-to-live in ticks; expired messages are dropped and counted separately)

For unicast/broadcast expansion, each `(sender, receiver)` hop is evaluated independently so partial loss occurs realistically (e.g., R1's broadcast may reach R2 while being lost to R3).

**Causal invariant**: `delivery_time = send_time + delay >= send_time` (default `min_delay = 1`). No message is ever delivered before its send time.

## 2. Drop Accounting (Distinguishing Loss Causes)

Every dropped message increments exactly one mutually exclusive counter:
1. `lost_sender_failed` — sender is permanently `FAILED` or isolated outbound.
2. `lost_receiver_failed` — receiver permanently `FAILED` (checked at send or delivery).
3. `lost_partition` — sender and receiver lie in different active network partitions (or node is `COMMUNICATION_ISOLATED`).
4. `lost_range` — topology edge absent (distance > range or obstacle/dead-zone block).
5. `lost_bandwidth` — sender's per-tick message/byte budget exhausted.
6. `lost_channel` — stochastic packet-loss model dropped the frame (Bernoulli, Gilbert-Elliott, distance-loss).
7. `lost_ttl` — TTL expired before delivery tick.

These ground-truth counters are visible ONLY to evaluation/metrics/visualization — never to agents!

## 3. Packet Loss Models (`packet_loss.py`)

### A. Bernoulli Loss
Each transmitted frame is independently dropped with probability $p \in [0, 1]$.

### B. Gilbert-Elliott (Two-State Markov Bursty Loss)
Per directed link `(u, v)`, maintains hidden channel state $X_t \in \{\text{GOOD}, \text{BAD}\}$:
- Transition matrix:
  - $P(X_{t+1} = \text{BAD} \mid X_t = \text{GOOD}) = p_{GB}$
  - $P(X_{t+1} = \text{GOOD} \mid X_t = \text{BAD}) = p_{BG}$
- Conditional drop probability:
  - $P(\text{drop} \mid \text{GOOD}) = \epsilon_G$ (typically small, e.g., $0.01$–$0.05$)
  - $P(\text{drop} \mid \text{BAD}) = \epsilon_B$ (typically high, e.g., $0.6$–$0.95$)
- Steady-state drop probability (for experimental calibration):
  $$\pi_B = \frac{p_{GB}}{p_{GB} + p_{BG}}, \quad p_{\text{avg}} = (1 - \pi_B)\epsilon_G + \pi_B \epsilon_B$$
- Mean burst length in BAD state: $1 / p_{BG}$ frames.

### C. Distance-Based Loss
For Euclidean distance $d$:
- If $d \le d_{\min}$: drop probability = `base_loss`.
- If $d_{\min} < d < d_{\max}$: smooth curve (linear or quadratic/exponent $\alpha$):
  $$p(d) = \text{base\_loss} + (1 - \text{base\_loss}) \left(\frac{d - d_{\min}}{d_{\max} - d_{\min}}\right)^{\alpha}$$
- If $d \ge d_{\max}$: drop probability = `1.0` (disconnected).
- Optional obstacle occlusion penalty or communication dead-zone multiplier.

### D. Composite Loss
Combines multiple models with independent probability composition:
$$p_{\text{total}} = 1 - \prod_k (1 - p_k)$$

## 4. Latency Models (`latency.py`)

Returns integer tick delay $d \ge \text{min\_delay}$:
- `ConstantLatencyModel`
- `UniformLatencyModel` ($[\text{low}, \text{high}]$)
- `ClippedNormalLatencyModel` (mean $\mu$, std $\sigma$, clipped to $[\text{min\_delay}, \text{max\_delay}]$)
- `DistanceBasedLatencyModel` ($\text{base} + \text{scale} \cdot d$)
- `HeavyTailLatencyModel` (shifted capped Pareto/lognormal for rare delayed heartbeats / out-of-order delivery)

Because variable delays allow message $m_2$ sent after $m_1$ to arrive before $m_1$, the network naturally models **out-of-order delivery** and **delayed heartbeats**.

## 5. Bandwidth Model (`bandwidth.py`)

Per-robot per-tick outbound budget (`max_messages_per_tick` and/or `max_bytes_per_tick`).
Drop policies:
- `drop_tail`: drop messages exceeding remaining budget in FIFO order.
- `priority`: sort outbound queue by message priority (`HEARTBEAT`, `RECONCILE_ACK`, `HANDOFF_ACK`, `FAILURE_VOTE`, `LEASE_RENEW`, `TASK_COMPLETED`, `CBBA_CONSENSUS`, `GREEDY_CLAIM`, `TASK_UPDATE`) before enforcing budget.

## 6. Topology & Partitions (`topology.py`, `partitions.py`)

- Topology graph built in NetworkX (`full`, `range`, `k_nearest`, `ring`), optionally masking edges crossing line-of-sight-blocking obstacles or dead-zones.
- `PartitionManager` enforces dynamic scheduled splits (arbitrary groups of robot IDs), single-robot isolation (`isolated_robots` set), and restoration/healing.
- Note: An isolated robot stays physically `ACTIVE` (or marks its own operational state `COMMUNICATION_ISOLATED` only after detecting loss of all peers via its own local heartbeat timeout — never by peeking at `PartitionManager`!).

