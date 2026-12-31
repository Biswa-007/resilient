# Task Allocation Algorithms

This document specifies the implemented decentralized task allocation algorithms, their cost functions, theoretical assumptions, and exact deviations or extensions beyond published literature.

---

## 1. Shared Cost / Reward Model

For robot $i$ and task $j$, capability feasibility requires:

$$\text{required\_capabilities}(j) \subseteq \text{capabilities}(i)$$

Let:
- $d(p_a, p_b) = \|p_b - p_a\|_2$ be Euclidean distance (or obstacle-aware path length when enabled).
- $w_d, w_p, w_c, w_b$ be non-negative configurable weights (`CostFunctionConfig`).
- $v_i > 0$ be robot nominal speed.
- $\text{prio}_j > 0$ be task priority.
- $\text{exec}_{ij}^{\text{greedy}} = \text{execution\_cost}_j / \eta_{ij}$ (in `base_allocator.py`, omitting `work_rate` and remaining `progress`); $\text{exec}_{ij}^{\text{cbba}} = \max(0, \text{execution\_cost}_j - \text{progress}_j) / (\eta_{ij} \cdot \text{work\_rate}_i)$ (in `cbba.py`).
- $\eta_{ij} = 1 + \text{specialist\_bonus} \cdot \max(0, |\text{caps}_i| - |\text{req}_j|) \ge 1$ (`capabilities.py`, note: rewards excess/generalist capabilities rather than narrow specialization).
- `battery.level` (raw energy units, NOT normalized fraction) and $e_{\text{est}}(i, j)$ (estimated energy units needed to travel to $j$ and execute it).

If `battery.can_afford(e_est, reserve_fraction)` is False (when `enforce_battery_constraint = True`) or capability requirements are unmet, the task is infeasible (`math.inf` cost / `-math.inf` path score).

### Cost (used by Greedy)

$$\text{cost}(i, j) = w_d \cdot d(x_i, x_j) + w_c \cdot \text{exec}_{ij}^{\text{greedy}} + w_b \cdot \frac{e_{\text{est}}(i, j)}{\max(\text{battery.level}, 10^{-3})} - w_p \cdot \text{prio}_j$$

### Time-Discounted Reward (used by CBBA)

Task reward is discounted exponentially with estimated **relative** arrival time $\tau_j^{\text{rel}}(p_i)$ along ordered path $p_i$ (resetting to `0.0` at each online `current_tick`):

$$S_i(p_i) = \sum_{j \in p_i} \left[ R_j \cdot \lambda^{\tau_j^{\text{rel}}(p_i)} \right] - w_d^{\text{cbba}} \cdot \text{travel}(p_i)$$

where:
- $R_j = w_p \cdot \text{prio}_j \cdot \eta_{ij}$ (positive base reward),
- $\lambda \in (0, 1)$ is the time-discount factor (default `0.995` per tick, configurable),
- $\tau_j^{\text{rel}}(p_i)$ is cumulative travel + prior remaining execution time along path $p_i$ starting from robot $i$'s current position and relative clock `0.0`,
- $w_d^{\text{cbba}}$ is configured via `CostFunctionConfig.cbba_travel_cost_weight` (default `0.0`).

> **CRITICAL — DMG & Convergence Caveat (Phase 2 Audit Finding `A1-D1`):** Pure time-discounted path reward **does NOT strictly satisfy Diminishing Marginal Gain (DMG)** even when `cbba_travel_cost_weight = 0.0`, `enforce_deadlines = False`, and `enforce_battery_constraint = False`. Because spatial clustering can shorten detours after inserting an earlier task and $\lambda^t$ is convex, `CBBAAllocator` admits verified DMG violations (`+7.8529` on a CBBA-buildable 3-task case) and an exact **period-4 full-state infinite cycle** (`R=3, T=6, L=4, discount_factor=0.995, cbba_travel_cost_weight=0.0`, full clique, zero loss; see `PHASE_2_SCIENTIFIC_AUDIT.md`). Setting `cbba_travel_cost_weight > 0` increases cycling frequency (`23/600` non-converging random trials at `1.0`). **Global optimality and unconditional convergence are NOT guaranteed** by the current uncapped scoring implementation.

When task $j$ has a deadline $D_j$, if $\text{current\_tick} + \tau_j^{\text{rel}}(p_i) + \text{exec}_{ij}^{\text{cbba}} > D_j + 10^{-9}$ and `enforce_deadlines = True`, `score_path` returns `-math.inf` for the entire candidate path (implicitly assuming `dt == 1.0` ticks per time unit).

---

## 2. Algorithm 1: Decentralized Greedy Allocation (`greedy.py`)

Each robot independently evaluates all known unassigned (or released) feasible tasks and selects the one minimizing `cost(i, j)` (tie-broken lexicographically by `task_id`).

Decentralized coordination step:
1. Robot broadcasts a `GREEDY_CLAIM(task_id, cost, epoch, robot_id)` message to reachable neighbors.
2. When two robots claim the same task (same `epoch`), the lower `cost` wins; exact ties break deterministically by lexicographically smaller `robot_id`.
3. The losing robot releases its claim locally and selects the next-best task on its next decision step.

Limitations:
- Myopic: optimizes single-task local cost, not multi-task bundle synergy or sequence.
- Under packet loss or partitions, duplicate claims can persist until messages propagate or reconnection triggers reconciliation.

---

## 3. Algorithm 2: Consensus-Based Bundle Algorithm (`cbba.py`)

Based on: **H.-L. Choi, L. Brunet, and J. P. How, "Consensus-Based Decentralized Auctions for Robust Task Allocation," IEEE Transactions on Robotics, Vol. 25, No. 4, pp. 912–926, August 2009.**

### Per-Agent Data Structures

Each robot $i$ maintains:
- `bundle` $b_i$: list of task IDs in the order added, $|b_i| \le L_t$ (`max_bundle_size`).
- `path` $p_i$: ordered execution sequence containing the same tasks as $b_i$.
- `winning_bids` $y_i[j] \in \mathbb{R}_{\ge 0}$: agent $i$'s current belief of the highest bid on task $j$.
- `winning_agents` $z_i[j] \in \{\text{robot\_id}, \text{None}\}$: agent $i$'s current belief of the winner for task $j$.
- `timestamps` $s_i[m] \in \mathbb{Z}_{\ge -1}$: latest consensus tick from agent $m$ known to agent $i$ (directly or transitively).

### Phase 1: Bundle Construction

While $|b_i| < L_t$:
1. For each eligible task $j \notin b_i$ (feasible and not marked completed):
   $$c_{ij} = \max_{n \in \{0, \dots, |p_i|\}} \left[ S_i(p_i \oplus_n j) - S_i(p_i) \right]$$
   where $p_i \oplus_n j$ inserts $j$ at index $n$ in $p_i$.
2. Bid validity check: $h_{ij} = 1$ if $c_{ij} > y_i[j] + \epsilon$ (or $|c_{ij} - y_i[j]| \le \epsilon$ and `robot_id < z_i[j]` for deterministic tie-breaking, documented below); else $0$.
3. If $\sum_j h_{ij} = 0$ (no valid task to add), break.
4. Select $J_i = \arg\max_j (c_{ij} \cdot h_{ij})$ (ties broken by smallest `task_id`) and optimal insertion index $n_{i, J_i}^*$.
5. Append $J_i$ to $b_i$, insert $J_i$ at $n_{i, J_i}^*$ in $p_i$, set $y_i[J_i] = c_{i, J_i}$, $z_i[J_i] = i$.

### Phase 2: Consensus and Conflict Resolution (Table I of Choi et al. 2009)

Upon receiving `(sender=k, y_k, z_k, s_k)` at tick $t$:
For every task $j$, agent $i$ applies the exact 3-action decision table (`UPDATE`: $y_{ij}=y_{kj}, z_{ij}=z_{kj}$; `RESET`: $y_{ij}=0, z_{ij}=\text{None}$; `LEAVE`: unchanged):

| Sender $z_{kj}$ | Receiver $z_{ij}$ | Action |
|---|---|---|
| $k$ | $i$ | If $y_{kj} > y_{ij}$ (or tie and $k < i$): UPDATE, else LEAVE |
| $k$ | $k$ | UPDATE |
| $k$ | $m \notin \{i, k\}$ | If $s_k[m] > s_i[m]$ OR $y_{kj} > y_{ij}$ (or tie and $k < m$): UPDATE, else LEAVE |
| $k$ | None | UPDATE |
| $i$ | $i$ | LEAVE |
| $i$ | $k$ | RESET |
| $i$ | $m \notin \{i, k\}$ | If $s_k[m] > s_i[m]$: RESET, else LEAVE |
| $i$ | None | LEAVE |
| $m \notin \{i, k\}$ | $i$ | If $s_k[m] > s_i[m]$ AND ($y_{kj} > y_{ij}$ or tie and $m < i$): UPDATE, else LEAVE |
| $m$ | $k$ | If $s_k[m] > s_i[m]$: UPDATE, else RESET |
| $m$ | $m$ | If $s_k[m] > s_i[m]$: UPDATE, else LEAVE |
| $m$ | $n \notin \{i, k, m\}$ | If $s_k[m] > s_i[m]$ AND $s_k[n] > s_i[n]$: UPDATE; elif $s_k[m] > s_i[m]$ AND $y_{kj} > y_{ij}$ (or tie and $m < n$): UPDATE; elif $s_k[n] > s_i[n]$ AND $s_i[m] > s_k[m]$: RESET; else LEAVE |
| $m$ | None | If $s_k[m] > s_i[m]$: UPDATE, else LEAVE |
| None | $i$ | LEAVE |
| None | $k$ | UPDATE |
| None | $m \notin \{i, k\}$ | If $s_k[m] > s_i[m]$: UPDATE, else LEAVE |
| None | None | LEAVE |

Timestamp vector update:
- $s_i[k] = \max(s_i[k], t_{\text{msg}})$ (in dynamic sim, `send_time` of message; in synchronous consensus round, sender iteration tick).
- For all $m \notin \{i, k\}$: $s_i[m] = \max(s_i[m], s_k[m])$.

### Bundle Release After Outbid and Removal (`O1`)

After resolving conflicts for all received messages in a tick, `_release_outbid_tasks` finds the **earliest** index $\bar{n}$ in $b_i$ such that $z_i[b_i[\bar{n}]] \neq i$ (skipping an actively locked `IN_PROGRESS` task when `cbba_lock_in_progress = True`).
For every non-locked task $j = b_i[n]$ with $n > \bar{n}$:
- If $z_i[j] == i$: reset $y_i[j] = 0$, $z_i[j] = \text{None}$. (Tasks already claimed by someone else keep that winner.)
Remove those entries from $b_i$ and $p_i$.

In addition, `_remove_single_task` performs the same tail reset whenever a task is removed due to completion tombstone, expiry, local epoch bump, or `force_yield_task` (`O1`). Since Phase 2 (`A1-D3`), `_remove_single_task` preserves `_active_locked_task` when another task earlier in `bundle` is removed. During dynamic online execution, tail reset is followed in the same tick by `build_bundle` re-bidding from the robot's current position and `rel_time = 0.0`.

> **Row 17 literal Table I note:** In `consensus.py`, when `z_kj = m`, `z_ij = n`, and `s_k[m] == s_i[m]` while `s_k[n] > s_i[n]`, the rule returns `LEAVE` (matching literal Choi et al. 2009 Table I `s_im > s_km`).

### Documented Simplifications & Extensions Beyond Choi et al. (2009)

1. **Deterministic tie-breaking**: When bids match within $\epsilon = 10^{-9}$, the lexicographically smaller `robot_id` wins.
2. **Non-FIFO stale-sender guard (`A1-D2`)**: Inside the same task epoch (`ek == ei`), `CBBAAllocator.handle_message` ignores consensus snapshots with `msg.send_time < s_i[sender_id]` so delayed variable-latency packets cannot resurrect released claims or wipe live claims. Strictly newer epochs (`ek > ei`) and monotonic completion tombstones still apply.
3. **Dynamic execution anchoring**: In classic static CBBA, robots bid from a fixed initial position before execution. In RESILIENT's online mission loop, robots re-run CBBA from their current position with `rel_time = 0.0` while protecting `IN_PROGRESS` tasks when `cbba_lock_in_progress = True` and respecting `epoch` numbers and `completed_tasks` tombstones. **Trade-off (`A1-D5`):** `cbba_lock_in_progress = True` can sustain same-epoch dual ownership if another robot holds a strictly higher bid, until completion tombstone or epoch bump resolves it.
4. **Epoch-versioned task release**: When the recovery subsystem releases an unreachable robot's task, it increments the task `epoch` so outdated `(y_i, z_i)` beliefs from an earlier epoch cannot override the re-opened auction.
5. **Packet loss / partitions**: Under dropped messages or disconnected components, convergence assumptions of Choi et al. (2009) do not hold until connectivity is restored.
6. **Non-DMG scoring (`A1-D1`)**: Neither `cbba_travel_cost_weight = 0.0` nor `cbba_travel_cost_weight > 0.0` strictly satisfies DMG; see the warning box in Section 1.

---

## 4. Algorithm 3: Extensible Hook (`ExperimentalAllocatorBase`)

`base_allocator.py` defines `ExperimentalAllocatorBase`, an abstract subclass whose `update_comm_estimates(peer_loss_estimates, peer_reachability)` hook accepts optional local communication-quality estimates alongside standard `BaseAllocator` inputs. No unvalidated/novel algorithm is claimed or fabricated.

