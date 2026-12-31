# Non-Clique CBBA Epoch-Bump Storm — Root-Cause & Liveness Mitigation Report

> **Provenance:** Controlled investigation and 620-trial (`seeds 0–19`) verification built on `Biswa-007/resilient` baseline commit `f31e716` (MIT `LICENSE`), preserved as the Phase 3 pause checkpoint on `main`. Historical (`val_20seed_*`) and earlier Phase 3 (`phase3_20seed_{alg,det,policy,topo}`) outputs were preserved untouched.
> **Scientific posture:** No claim of algorithmic novelty, global optimality, or universal CBBA convergence (`A1-D1`) is made. All mitigations are **opt-in** (`indirect_liveness_mode="none"`, `never_heard_cap_unreachable=False` by default) so baseline behavior remains 100% reproducible.

---

## 1. Executive Summary

In Phase 3 **P3-D** (`phase3_20seed_topo`), moving fault-free `cbba` (`fixed` detector, `wait_until_confirmed`, `8r/28t/260t`) from `full` to non-clique `range=45.0` or `k_nearest=3` caused **39.60 false failure declarations**, **107.55–108.90 `stale_yield_allocator_higher_epoch` (`ahe`) yields**, **245.70–283.30 `task_release_events`**, a **`-0.046` to `-0.052` drop in `work_efficiency`**, and a **`+5,596` to `+6,327 B/task` rise in radio traffic** (while Greedy's radio traffic *fell* by `-6,109` to `-8,296 B/task`).

Three coupled mechanisms explain the storm:
1. `CommunicationNetwork.send_batch` delivers `HEARTBEAT` strictly **1-hop**, while `FailureMonitor` tracks all `known_peer_ids` from `_origin_tick` and ignores `_indirect_alive` for `FIXED` (and `IMMEDIATE`/`ADAPTIVE_EWMA`/`PHI_ACCRUAL`). Across 20 fault-free `baseline` seeds, **95.8% (`k_nearest`)** and **75.4% (`range`)** of `CONFIRMED_FAILED` declarations fired while the observer already held a live indirect-alive report.
2. `_check_peer_task_reallocation` immediately bumps `new_epoch = max(lt.epoch, alloc_epoch) + 1` and broadcasts `TASK_UPDATE(release)` with no cooldown or indirect-liveness guard; `CBBAAllocator.step()` re-bids and broadcasts full `CBBA_CONSENSUS` tables (`~1,005 B`) every 1 tick, and `ek > ei` bypasses `cbba_lock_in_progress`, creating an unthrottled epoch escalation loop (up to **`ep=24`** on `k_nearest` and **`ep=23`** on `range`).
3. CBBA holds `~2.8×` more peer-owned beliefs per robot than Greedy (`5.65–5.85` vs `2.00–2.06`) and gossips full tables every tick vs Greedy's single `~112 B` claim every 2 ticks, amplifying radio bytes rather than reducing them.

Implementing opt-in monotonic transitive **`liveness_gossip`** (piggybacking `peer_id -> origin_send_tick` on `HEARTBEAT` with **explicit `size_bytes` billing**, `max()` replay protection, and `UNREACHABLE`-only capping that preserves `V6` 1-hop self-isolation):
- Eliminates **100% of false failure declarations (`39.60 → 0.00`) and higher-epoch yields (`108.90 → 0.00`)** on `k_nearest` (`baseline` and `permanent_failure`, `p_holm ≤ 7.3e-4`), and reduces `range` `baseline` false declarations by **`-80.3%` (`39.60 → 7.80`, `p_holm = 1.58e-7`)** and `ahe` by **`-99.3%` (`107.55 → 0.70`, `p_holm = 3.54e-12`)**.
- Improves `work_efficiency` significantly in **all 6 sparse scenario×topology cells** (`+0.0357` to `+0.0473`, `p_holm ≤ 0.0245`, `d_z = 0.80–1.47`).
- Yields **net radio byte savings in all 6 sparse cells** (`-10,110` to `-17,566 B/task`, `p_holm ≤ 2.3e-5`, `d_z = -1.59` to `-4.01`) despite paying explicit `+1,185` to `+1,402 B/task` (`~2%`) gossip overhead on `full`.
- Speeds up `recovery_detection_time_mean` on `reconnection` (`-5.55t` `k_nearest`, `p_holm = 3.04e-5`; `-4.63t` `range`, `p_holm = 1.55e-3`) and eliminates **all undetected observer pairs** on `permanent_failure` (`0.85/1.35 → 0.00`).
- Preserves **100% bit-exact parity (`max_abs_diff = 0.0` across 120 matched rows)** between `indirect_liveness_mode="none"` and P3-D `cbba`.

---

## 2. Workstream 1 — Topology Metrics & Regression Coverage

Fixed the P3-D schema gap so `topology`, `comm_range`, `k_neighbors`, `indirect_liveness_mode`, and `never_heard_cap_unreachable` are natively persisted and supported by aggregation/reporting:
- [metrics.py](file:///home/biswa/Projects/Resilient/src/resilient/evaluation/metrics.py) — emits `topology`, `comm_range`, `k_neighbors`, `indirect_liveness_mode`, `never_heard_cap_unreachable` in `compute_run_metrics()`.
- [aggregation.py](file:///home/biswa/Projects/Resilient/src/resilient/evaluation/aggregation.py) — adds `topology`, `indirect_liveness_mode`, `never_heard_cap_unreachable` to `key_cols`.
- [reports.py](file:///home/biswa/Projects/Resilient/src/resilient/evaluation/reports.py) — adds them to `group_cols`, `strata_cols`, and `compact_cols`.
- [test_topology_metric.py](file:///home/biswa/Projects/Resilient/tests/unit/test_topology_metric.py) — 5 unit regression tests verifying column emission, aggregation stratification, and reporting.

---

## 3. Workstream 2 — Root-Cause Trace Evidence

### 3.1 Three Coupled Causes (Code References)
1. **1-hop `HEARTBEAT` vs global peer monitoring:**
   - [network.py](file:///home/biswa/Projects/Resilient/src/resilient/communication/network.py) (`send_batch`, line 319): strictly 1-hop (`self.topology.are_connected(sender_id, target_id)`), no relaying.
   - [heartbeat.py](file:///home/biswa/Projects/Resilient/src/resilient/fault_detection/heartbeat.py) (`elapsed_since`, lines 150–154): returns `current_tick - self._origin_tick` even when `last_received_tick is None`.
   - [decision_engine.py](file:///home/biswa/Projects/Resilient/src/resilient/agents/decision_engine.py) (lines 124–133, 534–552): already sends `observed_peers` on `HEARTBEAT` and populates `FailureMonitor._indirect_alive`.
   - [failure_monitor.py](file:///home/biswa/Projects/Resilient/src/resilient/fault_detection/failure_monitor.py) (lines 216–223, 277–350): `_indirect_alive_count()` is consulted **only** for `CLASSIFIER` and `CONSENSUS` — ignored completely for `FIXED`, `IMMEDIATE`, `ADAPTIVE_EWMA`, and `PHI_ACCRUAL`.
   - **Hidden billing defect discovered:** `decision_engine.py` (lines 543–555) omitted `size_bytes=` on outbound `HEARTBEAT`, so `Message.__post_init__` always billed `DEFAULT_MESSAGE_BYTES[HEARTBEAT] = 96 B` regardless of payload growth.
2. **Unthrottled epoch-bump feedback loop:**
   - [decision_engine.py](file:///home/biswa/Projects/Resilient/src/resilient/agents/decision_engine.py) (`_check_peer_task_reallocation`, lines 854–886): every observer believing a task's owner is `CONFIRMED_FAILED` bumps `new_epoch = max(lt.epoch, alloc_epoch) + 1` and broadcasts `TASK_UPDATE(release)` with no cooldown or indirect-liveness guard.
   - [cbba.py](file:///home/biswa/Projects/Resilient/src/resilient/coordination/cbba.py) (lines 349–358, 380–389, 486–496, 553–577): `notify_task_released()` sets `_dirty = True`; `step()` re-bids at the bumped epoch and broadcasts full `CBBA_CONSENSUS` every 1 tick; `ek > ei` unconditionally overwrites ownership and **bypasses `cbba_lock_in_progress`**.
3. **CBBA vs Greedy amplification (seed 0 trace):**
   - `avg_peer_owned_beliefs` per robot: CBBA `5.85` (`range`) / `5.65` (`k_nearest`) vs Greedy `2.00` / `2.06` (`~2.8×` exposure).
   - Frame size: `CBBA_CONSENSUS` `~1,005 B` every 1 tick vs `GREEDY_CLAIM` `~112 B` every 2 ticks.
   - Total `TASK_RELEASED` (seed 0): CBBA `275` (`range`, 20 tasks, `max_ep=23`) / `188` (`k_nearest`, 12 tasks, `max_ep=24`) vs Greedy `46` (`max_ep=6`) / `39` (`max_ep=3`).

### 3.2 Connectivity & False-Declaration Classification (`20` seeds, `baseline`, `cbba`, `fixed`)

Total `CONFIRMED_FAILED` declarations across seeds `0–19`: **792** (mean `39.60`/seed) on both topologies.

| Topology | Connected Ticks (min–max) | `multihop_connected` (heard / never) | `disconnected_at_tick` (heard / never) | `1-hop` (heard / never) | `_indirect_alive_count > 0` at CF |
|---|---|---|---|---|---|
| `range` (`45.0`) | **87.3%** (`65.0–99.2%`) | **77.5%** (`53.0%` / `24.5%`) | **18.4%** (`7.1%` / `11.4%`) | **4.0%** (`0.5%` / `3.5%`) | **597/792 (75.4%)** |
| `k_nearest` (`k=3`) | **100.0%** (`100.0–100.0%`) | **97.5%** (`72.7%` / `24.7%`) | **0.0%** | **2.5%** (`0.3%` / `2.3%`) | **759/792 (95.8%)** |

Seed-0 graph details: `range` connected `197/260` ticks (`75.8%`, components `{1: 197, 2: 45, 3: 18}`, `40` singleton-island ticks, mean diameter `2.21`, max `5`); `k_nearest` connected `260/260` ticks (`100.0%`, mean diameter `2.83`, max `3`).

### 3.3 Seed-0 Radio Byte Decomposition (`baseline`)

| Alg | Topo | Total (`B/task`) | `CBBA_CONSENSUS` / `GREEDY_CLAIM` | `TASK_UPDATE` | `RECONCILE_SYNC` | `RECONCILE_ACK` | `HEARTBEAT` |
|---|---|---:|---:|---:|---:|---:|---:|
| `cbba` | `full` | 1,829,712 (`65,347`) | 881,888 (`876`) | 0 (`0`) | 112,640 (`80`) | 788,480 (`560`) | 39,936 (`416`) |
| `cbba` | `range` | 1,945,068 (`69,467`) | **1,110,700 (`1,105`)** | **39,600 (`275`)** | 167,408 (`119`) | 581,504 (`413`) | 39,936 (`416`) |
| `cbba` | `k_nearest` | 1,868,872 (`66,745`) | **1,131,432 (`1,124`)** | **27,072 (`188`)** | 163,184 (`116`) | 501,248 (`356`) | 39,936 (`416`) |
| `greedy` | `full` | 904,112 (`32,290`) | 44,688 (`399`) | 0 (`0`) | 101,504 (`80`) | 711,200 (`560`) | 39,936 (`416`) |
| `greedy` | `range` | 663,712 (`23,704`) | 53,312 (`476`) | 6,624 (`46`) | 138,080 (`116`) | 419,568 (`333`) | 39,936 (`416`) |
| `greedy` | `k_nearest` | 661,504 (`23,625`) | 53,088 (`474`) | 5,616 (`39`) | 122,512 (`100`) | 433,568 (`344`) | 39,936 (`416`) |

### 3.4 Representative Storm Escalation (`baseline`, `cbba`, `seed=0`)
- **`k_nearest`, task `t8` (`max_ep=24`, `38` releases, `19` `ahe` yields):** At `t=60`, `r6` (thinking `r0` is `CONFIRMED_FAILED`) emits `TASK_RELEASED(ep=1)` and re-bids `CBBA_CONSENSUS(ep=1, z=r6)`. At `t=62`, `r0` yields active `t8` (`reconcile_higher_epoch`), while `r0`, `r1`, and `r5` simultaneously bump `ep=2`. At `t=64`, `r6` yields (`ahe`, `winner=r0, ep=2`) and immediately bumps `ep=3` against `r1`. At `t=65`–`70`, `r7`, `r0/r1/r5`, and `r5` continue escalating to `ep=24`.
- **`range`, task `t3` (`max_ep=23`, `46` releases, `13` `ahe` yields):** At `t=60`, `r2, r4, r6, r7` simultaneously release `t3` from `r0` to `ep=1`; at `t=62`, `r1` bumps `ep=2` against `r2`; `r2` yields at `t=64` and `r1` bumps `ep=3` at `t=66`.

### 3.5 Why `consensus` / `classifier` Alone Don't Fully Fix Sparse Graphs
Diagnostic `baseline` `seed=0` check: on `k_nearest` (diameter `3`), `consensus` cut `ffd` `42 → 7` (`ahe 88 → 25`) and `classifier` cut `42 → 2` (`ahe 88 → 18`). On `range` (diameter up to `5` + temporary islands), `consensus` had `ffd=44, ahe=120` and `classifier` had `ffd=32, ahe=122` because existing 1-hop `observed_peers` only covers **diameter ≤ 2**.

---

## 4. Workstream 3 — 4-Way Design Comparison

| Approach | Local? | Diameter Coverage | Extra HB Overhead | Real Failure Delay | Loop / Zombie Risk | `V6` Self-Isolation Safety | Key Limitation |
|---|---|---|---|---|---|---|---|
| **`none` (baseline)** | Yes | `D = 1` only | `0 B` | `t_fail + 60` (`full`) | N/A (storm on `D ≥ 2`) | Preserved | Fails on all non-clique graphs |
| **`never_heard_cap_unreachable`** (1a) | Yes | Partial (never-heard only) | `0 B` | Unchanged for 1-hop neighbors; `UNREACHABLE` for never-heard | None | Safe if capped at `UNREACHABLE` | Still falsely confirms peers that move out of range after being heard |
| **`indirect_veto`** (3) | Yes | `D ≤ 2` only | `0 B` (reuses `observed_peers`) | Unchanged (`≤ 3H` report expiry) | Bounded 1-hop (`3H`) | Safe (caps at `UNREACHABLE`) | Fails on `D ≥ 3` (`A—B—C—D`) and misses transient drops |
| **`liveness_gossip`** (2, recommended) | Yes | **Arbitrary `D`** (up to `T_confirm / H`) | **`+12 B/entry`** (explicitly billed) | Unchanged (`max(confirm_timeout, 4H)`) | **Zero** (`max(cur, origin_tick)`, rejects `origin > rx`) | Safe (`_reachable_peers()` & `_active_peer_count()` stay 1-hop) | Across true graph cuts, partition ambiguity remains (FLP) |

**Key design safeguards verified:**
1. Store subject's monotonic **`origin_send_tick`** (not reporter's `send_time`), reject `p == self.robot_id` and `origin_tick > received_tick`, merge strictly with `max()`, and clear `_peer_liveness` inside `reset_for_recovery()`.
2. Apply confirmation guards to **both** `CLASSIFIER` and `else:` detector branches; cap only at `UNREACHABLE` (never `HEALTHY`) so `V6`'s team-wide self-isolation check remains strictly 1-hop.
3. Also guard `_check_peer_task_reallocation()` via `is_indirectly_alive()` so `immediate_on_suspect` and `lease_expiry` cannot leak around the veto.
4. Explicitly pass `size_bytes = DEFAULT_MESSAGE_BYTES[MessageType.HEARTBEAT] + 12 * len(liveness_map)` on outbound `HEARTBEAT` frames in `liveness_gossip` mode so bandwidth accounting cannot silently underbill gossip payload growth.

---

## 5. Workstream 4 — Opt-In Implementation & Targeted Tests

Modified files (minimal, opt-in defaults preserved):
- [configuration.py](file:///home/biswa/Projects/Resilient/src/resilient/core/configuration.py): Added `indirect_liveness_mode: Literal["none", "indirect_veto", "liveness_gossip"] = "none"`, `never_heard_cap_unreachable: bool = False`, and `liveness_gossip_veto_window: int | None = Field(default=None, ge=1)` on `FailureDetectionConfig`.
- [failure_monitor.py](file:///home/biswa/Projects/Resilient/src/resilient/fault_detection/failure_monitor.py): Added monotonic `_peer_liveness`, `export_liveness_map()`, `is_indirectly_alive()`, `_apply_confirmation_guards()`, and clearing inside `reset_for_recovery()`.
- [decision_engine.py](file:///home/biswa/Projects/Resilient/src/resilient/agents/decision_engine.py): Wired inbound/outbound `peer_liveness`, explicit `size_bytes` billing, and `is_indirectly_alive` skip in `_check_peer_task_reallocation()`.
- [run_experiment.py](file:///home/biswa/Projects/Resilient/scripts/run_experiment.py): Added optional `--indirect-liveness-modes` (default `["none"]`) and `--never-heard-cap-unreachable`.
- [test_indirect_liveness.py](file:///home/biswa/Projects/Resilient/tests/integration/test_indirect_liveness.py): 3 integration tests covering (1) 3-hop line-graph gossip suppression & explicit byte billing, (2) permanent-failure detection with no extra delay, stale/future replay rejection, and `reset_for_recovery()`, and (3) `indirect_veto` 2-hop vs 3-hop boundary, `never_heard_cap_unreachable`, `V6` self-isolation preservation, and `immediate_on_suspect` reallocation guard.

---

## 6. Workstreams 5 & 6 — Controlled 20-Seed Results (`620` Trials)

### 6.1 Execution & Integrity
| Batch | Design (`seeds 0–19`, `cbba`, `fixed`, `wait_until_confirmed`, `8r/28t/260t`, `comm_range=45.0`) | Trials | Wall Clock | Summed Sim Time | Max HWM RSS | `git_commit` | `O2` / `O3` Exact |
|---|---|---:|---:|---:|---:|---|---|
| `phase3_20seed_liveness` | `{baseline, permanent_failure, reconnection} × {full, range, k_nearest} × {none, indirect_veto, liveness_gossip}` | **540** | `462.95s` | `437.45s` | `195.21 MB` | `f31e716` (`540/540`) | `540/540` exact |
| `phase3_20seed_liveness_cap` | `{baseline, permanent_failure} × {range, k_nearest} × none + never_heard_cap_unreachable=True` | **80** | `67.41s` | `64.04s` | `187.89 MB` | `f31e716` (`80/80`) | `80/80` exact |

- **Total:** `620` trials, **`530.36s` (`8m 50s`)** wall clock, `620` unique `config_hash` & `sim_config_hash`.
- **Conservation checks (`combined_results.csv`, all `620/620` rows):** `O2` (`6` disjoint `stale_yield_*` sum vs `stale_yield_events`) `max_abs_err = 0`; `O3` Identities 1–4 (`total_messages`, `messages_lost_total`, `radio_tx_count`, `radio_tx_bytes`) all `max_abs_err = 0`.
- **Baseline parity check:** `phase3_20seed_liveness` `mode="none"` matches P3-D `cbba` identically (**`max_abs_diff = 0.0` across all `120/120` matched rows** covering `baseline` and `reconnection`).
- **Saved analysis artifacts:** `experiments/analysis/phase3_20seed_liveness/combined_results.csv` and `liveness_stratified_summary.json` (strict RFC-8259 JSON).
- **Statistical methodology:** Matched-seed (`0–19`, `n = 20`) paired comparisons via `compare_paired()` (Shapiro-Wilk normality test selecting `paired_t` + Cohen's `d_z` or `wilcoxon_signed_rank` + rank-biserial `rb`), stratified by `(scenario, topology, variant)`, with **Holm-Bonferroni** family-wise error correction (`p_holm`) and **95% bootstrap confidence intervals** (`diff_ci_low`, `diff_ci_high`, `seed=12345`).

### 6.2 `full` Topology Sanity Check (Means, `n = 20`)
On `full`, `indirect_veto` and `liveness_gossip` match `none` identically on every mission, failure-detection, and yield metric (`baseline`: `ffd=0.00`, `ahe=0.00`, `tcr=0.9911`, `mct=139.95`, `work_eff=0.9771`; `permanent_failure`: `ffd=0.00`, `det_delay=56.00`, `tcr=0.9857`, `mct=158.10`, `work_eff=0.9747`; `reconnection`: `ffd=32.00`, `rec_delay=1.00`, `tcr=0.9857`, `mct=174.40`, `work_eff=0.8053`). Explicit `liveness_gossip` HB overhead on `full` is **`+1,402.29 B/task` (`+2.1%`, `baseline`)**, **`+1,184.57 B/task` (`permanent_failure`)**, and **`+1,306.29 B/task` (`reconnection`)** (`p_holm ≤ 3.04e-4`, `rank_biserial = 1.000`).

### 6.3 Sparse Topology Means (`n = 20` per cell)

| Scenario | Topo | Variant | `ffd` | `fd_fpr` | `fd_fnr` | `det_delay` | `undet` | `rec_delay` | `ahe` | `rel` | `tcr` | `mct` | `work_eff` | `radio_B/task` |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `baseline` | `k_nearest` | `none` | 39.60 | 0.1950 | — | — | 0.00 | — | 108.90 | 245.70 | 0.9768 | 159.80 | 0.9256 | 71,388 |
| `baseline` | `k_nearest` | `none+cap` | 24.70 | 0.1585 | — | — | 0.00 | — | 38.75 | 64.00 | 0.9893 | 149.20 | 0.9403 | 64,897 |
| `baseline` | `k_nearest` | `indirect_veto` | 4.10 | 0.0184 | — | — | 0.00 | — | 3.90 | 6.70 | 0.9893 | 149.05 | 0.9691 | 57,488 |
| `baseline` | `k_nearest` | **`liveness_gossip`** | **0.00** | **0.0000** | — | — | 0.00 | — | **0.00** | **0.00** | 0.9875 | **145.45** | **0.9729** | **57,736** |
| `baseline` | `range` | `none` | 39.60 | 0.1656 | — | — | 0.00 | — | 107.55 | 283.30 | 0.9857 | 159.20 | 0.9310 | 72,119 |
| `baseline` | `range` | `none+cap` | 24.70 | 0.1179 | — | — | 0.00 | — | 32.50 | 63.85 | 0.9911 | 154.50 | 0.9550 | 64,315 |
| `baseline` | `range` | `indirect_veto` | 23.70 | 0.0653 | — | — | 0.00 | — | 26.30 | 54.20 | 0.9875 | 147.40 | 0.9512 | 60,279 |
| `baseline` | `range` | **`liveness_gossip`** | **7.80** | **0.0186** | — | — | 0.00 | — | **0.70** | **3.25** | **0.9929** | 149.00 | **0.9719** | **54,553** |
| `perm_fail` | `k_nearest` | `none` | 29.40 | 0.1440 | 0.2210 | 49.09 | 0.85 | — | 88.15 | 210.75 | 0.9732 | 162.90 | 0.9272 | 63,593 |
| `perm_fail` | `k_nearest` | `none+cap` | 16.90 | 0.1150 | 0.3353 | 49.09 | 0.85 | — | 27.65 | 44.75 | 0.9804 | 154.85 | 0.9483 | 58,779 |
| `perm_fail` | `k_nearest` | `indirect_veto` | 0.45 | 0.0002 | 0.2416 | 47.11 | 0.00 | — | 0.95 | 3.90 | 0.9786 | 152.30 | 0.9617 | 52,785 |
| `perm_fail` | `k_nearest` | **`liveness_gossip`** | **0.00** | **0.0000** | 0.2853 | 55.64 | **0.00** | — | **0.00** | **3.00** | 0.9750 | 155.40 | **0.9644** | **53,483** |
| `perm_fail` | `range` | `none` | 35.40 | 0.1561 | 0.1884 | 44.83 | 1.35 | — | 96.05 | 245.00 | 0.9714 | 168.00 | 0.9196 | 63,433 |
| `perm_fail` | `range` | `none+cap` | 19.30 | 0.1012 | 0.3527 | 44.83 | 1.35 | — | 25.35 | 46.25 | 0.9750 | 164.15 | 0.9520 | 56,989 |
| `perm_fail` | `range` | `indirect_veto` | 20.35 | 0.0595 | 0.2082 | 42.50 | 0.35 | — | 20.50 | 46.00 | 0.9768 | 156.00 | 0.9588 | 53,336 |
| `perm_fail` | `range` | **`liveness_gossip`** | **7.00** | **0.0193** | 0.2836 | 54.82 | **0.00** | — | **0.70** | **7.75** | **0.9804** | 162.45 | **0.9642** | **49,940** |
| `reconnect` | `k_nearest` | `none` | 59.30 | 0.2512 | — | — | 0.00 | 8.61 | 120.65 | 244.25 | 0.9696 | 182.35 | 0.7617 | 66,325 |
| `reconnect` | `k_nearest` | `indirect_veto` | 42.85 | 0.1254 | — | — | 0.00 | 3.94 | 21.45 | 63.00 | 0.9732 | 174.85 | 0.7866 | 55,553 |
| `reconnect` | `k_nearest` | **`liveness_gossip`** | **33.80** | **0.0679** | — | — | 0.00 | **3.06** | **2.70** | **36.20** | 0.9786 | 173.90 | **0.7974** | **53,391** |
| `reconnect` | `range` | `none` | 54.90 | 0.2368 | — | — | 0.00 | 9.03 | 83.50 | 203.05 | 0.9643 | 179.05 | 0.7725 | 63,975 |
| `reconnect` | `range` | `indirect_veto` | 50.35 | 0.1670 | — | — | 0.00 | 4.79 | 24.10 | 76.00 | 0.9714 | 174.00 | 0.7906 | 55,025 |
| `reconnect` | `range` | **`liveness_gossip`** | **43.55** | **0.0863** | — | — | 0.00 | **4.40** | **6.40** | **49.50** | 0.9750 | 176.90 | **0.8116** | **52,937** |

### 6.4 Key Paired Comparisons (`liveness_gossip - none`, Holm-Adjusted, `n = 20`)

| Metric | Scenario | Topo | Mean Diff | 95% Bootstrap CI | `p_holm` | Effect Size | Test |
|---|---|---|---:|---:|---:|---:|---|
| `ffd` | `baseline` | `k_nearest` | `-39.60` | `[-41.70, -37.60]` | `9.23e-18` | `d_z = -8.184` | `paired_t` |
| `ffd` | `baseline` | `range` | `-31.80` | `[-38.30, -25.45]` | `1.58e-7` | `d_z = -2.150` | `paired_t` |
| `ffd` | `perm_fail` | `k_nearest` | `-29.40` | `[-30.80, -27.90]` | `7.29e-4` | `rb = -1.000` | `wilcoxon` |
| `ffd` | `perm_fail` | `range` | `-28.40` | `[-32.90, -23.80]` | `6.35e-9` | `d_z = -2.626` | `paired_t` |
| `ffd` | `reconnect` | `k_nearest` | `-25.50` | `[-27.25, -23.75]` | `1.74e-15` | `d_z = -6.166` | `paired_t` |
| `ffd` | `reconnect` | `range` | `-11.35` | `[-17.20, -4.50]` | `0.0286` | `rb = -0.743` | `wilcoxon` |
| `ahe` | `baseline` | `k_nearest` | `-108.90` | `[-120.55, -97.45]` | `2.08e-12` | `d_z = -4.212` | `paired_t` |
| `ahe` | `baseline` | `range` | `-106.85` | `[-117.70, -95.90]` | `3.54e-12` | `d_z = -4.079` | `paired_t` |
| `ahe` | `perm_fail` | `k_nearest` | `-88.15` | `[-98.95, -77.40]` | `9.53e-11` | `d_z = -3.363` | `paired_t` |
| `ahe` | `perm_fail` | `range` | `-95.35` | `[-107.15, -82.40]` | `6.19e-4` | `rb = -1.000` | `wilcoxon` |
| `ahe` | `reconnect` | `k_nearest` | `-117.95` | `[-139.51, -97.60]` | `2.42e-8` | `d_z = -2.414` | `paired_t` |
| `ahe` | `reconnect` | `range` | `-77.10` | `[-100.60, -55.80]` | `2.41e-5` | `d_z = -1.472` | `paired_t` |
| `det_delay` | `perm_fail` | `k_nearest` | `+6.55` | `[+4.26, +9.06]` | `5.77e-4` | `d_z = +1.128` | `paired_t` |
| `det_delay` | `perm_fail` | `range` | `+9.99` | `[+6.28, +13.85]` | `5.77e-4` | `d_z = +1.127` | `paired_t` |
| `rec_delay` | `reconnect` | `k_nearest` | `-5.55` | `[-7.47, -3.93]` | `3.04e-5` | `d_z = -1.402` | `paired_t` |
| `rec_delay` | `reconnect` | `range` | `-4.63` | `[-6.59, -2.68]` | `1.55e-3` | `d_z = -0.961` | `paired_t` |
| `work_eff` | `baseline` | `k_nearest` | `+0.0473` | `[+0.0279, +0.0701]` | `4.34e-3` | `d_z = +1.007` | `paired_t` |
| `work_eff` | `baseline` | `range` | `+0.0409` | `[+0.0288, +0.0529]` | `6.06e-5` | `d_z = +1.468` | `paired_t` |
| `work_eff` | `perm_fail` | `k_nearest` | `+0.0372` | `[+0.0262, +0.0486]` | `1.33e-4` | `d_z = +1.379` | `paired_t` |
| `work_eff` | `perm_fail` | `range` | `+0.0445` | `[+0.0275, +0.0632]` | `2.27e-3` | `d_z = +1.078` | `paired_t` |
| `work_eff` | `reconnect` | `k_nearest` | `+0.0357` | `[+0.0170, +0.0536]` | `0.0240` | `d_z = +0.815` | `paired_t` |
| `work_eff` | `reconnect` | `range` | `+0.0391` | `[+0.0177, +0.0601]` | `0.0245` | `d_z = +0.803` | `paired_t` |
| `radio_B/task` | `baseline` | `k_nearest` | `-13,652` | `[-15,215, -11,924]` | `2.29e-5` | `rb = -1.000` | `wilcoxon` |
| `radio_B/task` | `baseline` | `range` | `-17,566` | `[-19,454, -15,672]` | `5.12e-12` | `d_z = -4.006` | `paired_t` |
| `radio_B/task` | `perm_fail` | `k_nearest` | `-10,110` | `[-11,503, -8,760]` | `2.07e-10` | `d_z = -3.216` | `paired_t` |
| `radio_B/task` | `perm_fail` | `range` | `-13,493` | `[-15,203, -11,803]` | `7.33e-11` | `d_z = -3.433` | `paired_t` |
| `radio_B/task` | `reconnect` | `k_nearest` | `-12,934` | `[-14,754, -11,219]` | `2.61e-10` | `d_z = -3.163` | `paired_t` |
| `radio_B/task` | `reconnect` | `range` | `-11,037` | `[-14,074, -8,050]` | `1.20e-5` | `d_z = -1.589` | `paired_t` |
| `tcr` | all 6 sparse | `k_nearest` / `range` | `+0.0018` to `+0.0107` | spans `0` in 5/6 | `1.000` (NS) | `rb = 0.11–0.67` | `wilcoxon` |
| `mct` | `baseline` | `k_nearest` | `-14.35` | `[-22.65, -6.35]` | `0.0679` (NS) | `d_z = -0.748` | `paired_t` |

*(Notable secondary result: `indirect_veto - none` beat baseline on `baseline range` `mct` by `-11.80t`, CI `[-17.15, -6.45]`, `p_holm = 0.00978`, `d_z = -0.948`, and beat `none` on `k_nearest` `ffd` by `-35.50` / `ahe` by `-105.00`, but left `range` `ffd` at `23.70` due to `D ≥ 3`.)*

---

## 7. Scientific Caveats & Interpretation

1. **Why baseline `detection_delay_mean` looked *faster* (`49.09` / `44.83` vs `55.64` / `54.82`):** Baseline pre-confirmed non-neighbor peers (`r0, r1, r5, r7` at `t=60–61`) *before* `r2` actually died at `t=65` (causing `undetected = 0.85 / 1.35` and `11–16` tick artifact delays). `liveness_gossip` restored the true unbiased `~55–56` tick timeout and eliminated all undetected observer pairs (`0.00`).
2. **Remaining `range` gap (`ffd = 7.80`, `ahe = 0.70` on `baseline`):** Caused by the **`18.4%`** of ticks when `range=45.0` temporarily splits into 2–3 disconnected islands (fundamental partition ambiguity — no local heartbeat gossip can cross a true graph cut).
3. **`tcr` ceiling effect:** All variants sit at `0.964–0.993`; no `tcr` difference is Holm-significant (`p_holm = 1.0`). Continuous metrics (`work_efficiency`, `ffd`, `ahe`, `radio_B/task`, `rec_delay`) expose the true operational effect.
4. **Bandwidth-constrained regime untested with gossip:** Explicit `size_bytes` accounting is implemented and unit-tested, but `bandwidth_enabled=True` has not yet been swept across `liveness_gossip` at larger fleet sizes (`N = 20–30`).
5. **Pre-existing caveats unchanged:** `O1` tail-reset default, `A1-D1` uncapped CBBA DMG violation/cycle, `A1-D5` lock-induced same-epoch dual ownership, and `V6` staggered-heartbeat/2-robot edge cases remain documented in `PROJECT_CONTEXT.md`.

---

## 8. Reproducibility Commands & Validation

```bash
source .venv/bin/activate

# Primary 540-trial sweep (462.95s wall, 195.21 MB HWM RSS)
python scripts/run_experiment.py \
  --scenarios baseline permanent_failure reconnection \
  --algorithms cbba --detectors fixed --policies wait_until_confirmed \
  --topologies full range k_nearest --comm-range 45.0 \
  --indirect-liveness-modes none indirect_veto liveness_gossip \
  --cost-min 12 --cost-max 26 --deadline-fraction 0.6 --deadline-min 90 --deadline-max 240 \
  --seeds 20 --seed-start 0 --robots 8 --tasks 28 --ticks 260 \
  --save-artifacts --output-dir experiments/results/phase3_20seed_liveness

# 80-trial never_heard_cap ablation (67.41s wall, 187.89 MB HWM RSS)
python scripts/run_experiment.py \
  --scenarios baseline permanent_failure \
  --algorithms cbba --detectors fixed --policies wait_until_confirmed \
  --topologies range k_nearest --comm-range 45.0 \
  --indirect-liveness-modes none --never-heard-cap-unreachable \
  --cost-min 12 --cost-max 26 --deadline-fraction 0.6 --deadline-min 90 --deadline-max 240 \
  --seeds 20 --seed-start 0 --robots 8 --tasks 28 --ticks 260 \
  --save-artifacts --output-dir experiments/results/phase3_20seed_liveness_cap

# Canonical validation
python scripts/validate.py
```

**Canonical validation (`.venv/bin/python scripts/validate.py`):**
- Ruff lint: **PASS** (`0.04s`, `All checks passed!`)
- Mypy type check: **PASS** (`0.28s`, `Success: no issues found in 83 source files`)
- Pytest suite (full, incl. performance benchmarks): **PASS** (`92 passed, 1 xfailed in 62.75s`, `64.57s` step, `0` warnings)
