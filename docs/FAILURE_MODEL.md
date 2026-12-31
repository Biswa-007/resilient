# Failure Model and Detection Strategies

## 1. Ground-Truth Fault Types

RESILIENT explicitly separates ground-truth fault types from agent-perceived suspicion states:

| Fault Type | Physical Status | Comms Status | Recoverable? |
|---|---|---|---|
| Temporary packet loss (Bernoulli / Gilbert-Elliott) | Alive, executes tasks | Partial message drops | Self-recovers stochastically |
| Communication isolation (single node) | Alive, executes tasks | All inbound/outbound blocked | Yes (scheduled reconnect) |
| Network partition (multi-node split) | Alive, intra-group comms intact | Inter-group blocked | Yes (scheduled heal) |
| Delayed / out-of-order heartbeats | Alive | High latency / reordering | Self-recovers |
| Permanent robot failure | Stopped (no movement, task work, or comms) | Silent | No (unless explicit recovery event scheduled) |
| Battery depletion (optional) | Stops when battery = 0 | Silent | No |

## 2. Suspicion States (`suspicion_state.py`)

Each robot maintains a per-peer `PeerAssessment` using five distinguishable states:

- `HEALTHY`: recent heartbeat received within expected window.
- `SUSPECTED`: missed heartbeat(s) beyond warning threshold; insufficient evidence to declare failure.
- `UNREACHABLE`: prolonged silence consistent with either isolation/partition or failure; robot cannot be contacted directly.
- `CONFIRMED_FAILED`: detector crossed failure-declaration threshold (may still be a **false positive** in ground truth if the peer is merely isolated!).
- `RECOVERED`: previously `UNREACHABLE` or `CONFIRMED_FAILED` peer resumed sending heartbeats/messages; transitions back to `HEALTHY` after stabilization (or immediately on next valid heartbeat while recording the recovery event).

Core principle: **Unreachability is NOT equivalent to physical failure.**

## 3. Heartbeat Protocol (`heartbeat.py`)

Every non-failed robot emits a `HEARTBEAT` every `heartbeat_interval` ticks (default 5) carrying:
- `seq_num` (monotonic per sender, enabling packet-loss estimation via missing sequence numbers!)
- `sent_tick`
- `operational_state`
- `active_task_id` and `active_task_progress`
- `observed_peers` (set of peer IDs recently heard by sender, for consensus verification)
- `estimated_loss_rate` (sender's recent inbound estimate)

Each receiver records:
- last heard tick and sequence number,
- sliding window of heartbeat inter-arrival times (IAT),
- sequence-gap estimate of inbound packet loss $\hat{p}_{\text{loss}}(k)$ from peer $k$.

## 4. Implemented Failure Detectors

### A. Immediate Timeout (`immediate`)
- If time since last heartbeat $\Delta t \ge \text{heartbeat\_interval} \cdot k_{\text{imm}}$ (default $k_{\text{imm}} = 2$, i.e., first missed heartbeat after margin), immediately declare `CONFIRMED_FAILED`.
- Expected behavior (hypothesis to test experimentally): very fast detection delay on permanent failures, high false-positive rate under bursty packet loss or brief delays.

### B. Fixed Timeout (`fixed`)
- Transitions:
  - $\Delta t \ge T_{\text{suspect}} \rightarrow \text{SUSPECTED}$
  - $\Delta t \ge T_{\text{unreachable}} \rightarrow \text{UNREACHABLE}$
  - $\Delta t \ge T_{\text{fail}} \rightarrow \text{CONFIRMED\_FAILED}$
- Simple, predictable, but sensitive to parameter tuning across varying network regimes.

### C. Adaptive Timeout (`adaptive_ewma` and `phi_accrual`)

1. **EWMA + Variance + Loss-Aware Margin (`adaptive_ewma`)**:
   - Tracks EWMA mean $\hat{\mu}$ and mean deviation $\hat{\sigma}$ of observed heartbeat IAT (inspired by Jacobson/Karels RTO estimation):
     $$\hat{\mu} \leftarrow (1 - \alpha)\hat{\mu} + \alpha \cdot \text{iat}, \quad \hat{\sigma} \leftarrow (1 - \beta)\hat{\sigma} + \beta \cdot |\text{iat} - \hat{\mu}|$$
   - Scales the timeout by observed loss factor $(1 + \gamma \cdot \hat{p}_{\text{loss}})$ and caps to `[min_timeout, max_timeout]`:
     $$T_{\text{fail}} = \text{clip}\!\left((\hat{\mu} + m \cdot \max(\hat{\sigma}, \sigma_{\min})) \cdot \frac{1}{1 - \min(\hat{p}_{\text{loss}}, 0.75)},\; T_{\min},\; T_{\max}\right)$$
   - Caveat: During sudden complete silence after previously clean links, $\hat{p}_{\text{loss}}$ only reflects *prior* loss history; it cannot foresee an abrupt partition.

2. **Phi Accrual Failure Detector (`phi_accrual`)**:
   - Based on **N. Hayashibara, X. Défago, R. Yared, and T. Katayama, "The $\varphi$ Accrual Failure Detector," IEEE SRDS, 2004.**
   - Models inter-arrival time distribution using a sliding window normal approximation $\mathcal{N}(\mu, \sigma^2)$ (floored variance $\sigma_{\min}^2$ to avoid division by zero), computing suspicion level:
     $$\varphi(t_{\text{now}}) = -\log_{10} P_{\text{later}}(\Delta t) = -\log_{10}\!\left(1 - \Phi\!\left(\frac{\Delta t - \mu}{\sigma}\right)\right)$$
   - Thresholds: $\varphi \ge \varphi_{\text{suspect}} \rightarrow \text{SUSPECTED}$, $\varphi \ge \varphi_{\text{unreachable}} \rightarrow \text{UNREACHABLE}$, $\varphi \ge \varphi_{\text{fail}} \rightarrow \text{CONFIRMED\_FAILED}$.
   - Caveat: With few samples ($< n_{\min}$), variance estimates are unreliable; `uncertainty` is explicitly flagged high and fallback uses `heartbeat_interval`.

### D. Consensus-Based Verification (`consensus`)
- Wraps an underlying local detector (`fixed` or `adaptive_ewma`).
- When robot $i$ suspects peer $k$ (`SUSPECTED` / `UNREACHABLE`), it broadcasts `FAILURE_VOTE(target=k, state, last_heard_k, tick)` to reachable neighbors.
- Before escalating `UNREACHABLE -> CONFIRMED_FAILED`, robot $i$ checks reachable neighbor observations:
  - If **any** reachable neighbor reports having heard $k$ more recently than $i$'s threshold (indirect liveness proof!), $i$ holds $k$ at `UNREACHABLE` (refuses to confirm failure!).
  - Escalates to `CONFIRMED_FAILED` only after quorum of reachable neighbors (configurable fraction `quorum_fraction`) also reports `UNREACHABLE`/`CONFIRMED_FAILED` (or explicitly records isolated-observer mode when $i$ has 0 reachable neighbors, refusing to confirm failure while self-isolated!).
- Limitation: A **multi-node partition** causes all nodes in group A to agree they cannot hear group B's nodes; consensus alone cannot distinguish a clean network partition from simultaneous death of group B without additional evidence!

### E. Extensible Evidence-Based Failure Classifier (`classifier`)
- Provides a clean abstract interface `FailureClassifier` plus a baseline heuristic implementation `EvidenceBasedFailureClassifier` (NOT claimed as novel or optimal).
- Combines explicitly tracked evidence sources (each marked `present` or `missing`):
  1. Heartbeat silence ratio ($\Delta t / T_{\text{expected}}$).
  2. Observed inbound packet loss estimate $\hat{p}_{\text{loss}}$.
  3. Recent channel quality / global-to-local link loss estimate among *other* peers (correlated outage signal: if many peers degraded simultaneously, likely network issue, not single-robot failure!).
  4. Neighbor reachability votes (indirect liveness).
  5. Reported task progress (stalled vs advancing when last heard).
- Produces `ClassificationResult(state, p_node_failure, p_comm_loss, uncertainty, evidence_used, evidence_missing, rationale)`.
- Missing evidence directly increases `uncertainty` rather than silently imputing 0.

## 5. Recovery & Task Reallocation Trade-Off

No single timeout or lease eliminates both risks simultaneously:
- **Reassign too eagerly** -> unnecessary disruption, duplicate assignments, duplicate execution/completions when isolated robot reconnects.
- **Wait too long** -> stalled mission progress when robot genuinely suffered permanent failure.

`recovery/task_reallocation.py` exposes explicit selectable policies (`immediate_on_suspect`, `wait_until_confirmed`, `lease_expiry`, `conservative_hold`) so experiments can measure this trade-off empirically.

