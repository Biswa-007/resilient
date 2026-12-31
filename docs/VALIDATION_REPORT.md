# RESILIENT — Independent Validation Report

- **Date:** 2026-12-30
- **Framework Version:** `resilient-sim 0.1.0`
- **Target Host:** Ubuntu 24.04.5 LTS, Intel Core i5-1240P (12C/16T), 7.5 GiB RAM, Python 3.12.3 (CPU-only)
- **Scope:** Independent audit of architecture fidelity, CBBA (Choi, Brunet & How, 2009), communication impairment models, failure detection, recovery/reconciliation, metrics/statistics, experimental fairness, UI smoke test, defect remediation, regression testing, 20-seed experiments, topology profiling, and cross-process reproducibility.
- **No-New-Features Policy:** Only verified engineering defects and UI deprecation warnings were fixed; no new algorithmic features were added and no working algorithms were tuned to flatter scores.

---

## 1. Executive Summary

The independent audit inspected source code line by line across `core/`, `coordination/`, `communication/`, `fault_detection/`, `recovery/`, `agents/`, `evaluation/`, `experiments/`, and `visualization/`.

- **16 defects/UX issues** (`D1`–`D16`) were identified. **12** verified defects were fixed immediately with targeted regression tests; **4** methodological/metric nuances were documented without silently altering core algorithm semantics.
- Static checks: `ruff check src tests scripts` passed (0 issues); `mypy src` passed (0 issues across 69 files).
- Automated tests: `PYTHONPATH="" .venv/bin/pytest -m "not performance"` — **42 passed, 0 failed** (including 9 new regression tests in [test_validation_regressions.py](file:///home/biswa/Projects/Resilient/tests/integration/test_validation_regressions.py)).
- Cross-process reproducibility: **bit-identical** metric output across two separate Python invocations (`identical=True`).
- **760 new 20-seed trials** + **8 fresh-process topology benchmarks** completed sequentially with peak RSS **208.9–214.6 MB**.
- **Streamlit UI**: All 8 pages and simulation controls passed Streamlit's official `AppTest` harness (`warnings=0`, zero exceptions). Live Chrome DevTools visual click-through could **not** run because Chrome remote debugging was unavailable (`DevToolsActivePort` missing).

---

## 2. Defect & Finding Registry

### Fixed Engineering Defects

| ID | Severity | File & Function | Reproduction | Expected | Actual (Pre-Fix) | Correction & Regression Test |
| --- | --- | --- | --- | --- | --- | --- |
| **D1** | High | [cbba.py](file:///home/biswa/Projects/Resilient/src/resilient/coordination/cbba.py) `CBBAAllocator.handle_message` | Hold `t0` with `_active_locked_task="t0"` (`epoch=0`); receive `CBBA_CONSENSUS` with `t0` at `epoch=1`, `winning_agents["t0"]=None`. | Authoritative newer-epoch override unlocks `t0` and releases `t0` + dependent tail from `bundle`/`path`. | `_release_outbid_tasks(locked_task_id=...)` skipped `t0`, leaving `t0` inside `bundle`/`path` while `winning_agents["t0"]` was `None`. | Track `epoch_overridden` set; clear `_active_locked_task` if overridden to another/no owner. Tested in `test_d1_cbba_epoch_override_releases_locked_active_task`. |
| **D2** | Medium-High | [network.py](file:///home/biswa/Projects/Resilient/src/resilient/communication/network.py) `CommunicationNetwork.deliver_due` | Send frame at `t=0` with `delay=5`; isolate receiver or partition at `t=2`; call `deliver_due(5)`. | Hard isolation/partition blocks in-flight frames crossing the boundary (`lost_partition += 1`). | `deliver_due` checked only `failed_ids`, delivering pre-isolation in-flight frames during blackout. | Check `self.partitions.can_communicate(msg.sender_id, msg.receiver_id)` inside `deliver_due`. Tested in `test_d2_inflight_messages_dropped_on_isolation_and_conservation`. |
| **D3** | High | [heartbeat.py](file:///home/biswa/Projects/Resilient/src/resilient/fault_detection/heartbeat.py) `HeartbeatTracker.record_heartbeat` | Deliver `seq=0 (t=1)`, `seq=2 (t=11)`, then delayed `seq=1 (t=12)`. | Late `seq=1` reconciles gap (`gap_lost_count: 1 -> 0`), keeps window length `3`, does not emit bogus `iat=1`. | Appended extra `1` (window length `4`), kept `gap_lost_count=1` permanently, and polluted `inter_arrival_times` with `iat=1`. | Added bounded `missing_seqs` reconciliation and skipped `iat`/`last_received_tick` updates for late out-of-order frames. Tested in `test_d3_heartbeat_ooo_reconciles_loss_and_preserves_iat`. |
| **D4** | High | [failure_monitor.py](file:///home/biswa/Projects/Resilient/src/resilient/fault_detection/failure_monitor.py) `FailureMonitor.record_heartbeat` | (a) Receive `r2` hb `sent_tick=40` then stale `sent_tick=10` both observing `r1`. (b) Mark `r1` `CONFIRMED_FAILED` at `t=35`, deliver stale pre-crash `sent_tick=2` at `t=40`. | (a) Keep fresher indirect tick `40`. (b) Do not flip `CONFIRMED_FAILED -> RECOVERED` from a pre-crash frame. | (a) Overwrote `40` with `10`. (b) Spurious `RECOVERED` transition from delayed old heartbeat. | Monotonic guard on `_indirect_alive` and `_last_hb_sent_tick` + pre-failure `sent_tick` guard. Tested in `test_d4_stale_heartbeat_does_not_overwrite_indirect_or_resurrect_failed`. |
| **D5** | High | [decision_engine.py](file:///home/biswa/Projects/Resilient/src/resilient/agents/decision_engine.py) `DecisionEngine._apply_reconciliation` | Robot owns `t0` (`epoch=0`, `active_task_id="t0"`); receives `RECONCILE_SYNC` with `t0` `UNASSIGNED`, `owner=None`, `epoch=1`. | Releases `t0`, removes lease, clears `active_task_id`, increments `stale_yields`, emits `STALE_ASSIGNMENT_YIELDED`. | Released `lt` and allocator, but left `active_task_id="t0"` and lease untouched without incrementing `stale_yields`. | Added lease removal, `active_task_id` clearing, `stale_yields += 1`, and event emission. Tested in `test_d5_and_d6_reconciliation_release_and_lease_renew_ownership_safety`. |
| **D6** | High | [decision_engine.py](file:///home/biswa/Projects/Resilient/src/resilient/agents/decision_engine.py) `DecisionEngine.step` (`LEASE_RENEW`) | `r1` owns `t0` (`epoch=0`); receives stale same-epoch `LEASE_RENEW` from `r3`. | Ignore stale same-epoch renewal from non-owner; only accept if `epoch > lt.epoch` (syncing allocator) or same-epoch current/empty owner. | Blindly reassigned `lt.owner_id = "r3"` while `r1.allocator` still believed `"r1"` owned `t0` (silent split-brain). | Added epoch/owner validation and synchronized `allocator.force_yield_task` on higher-epoch takeover. Tested in `test_d5_and_d6_reconciliation_release_and_lease_renew_ownership_safety`. |
| **D8** | Medium | [metrics.py](file:///home/biswa/Projects/Resilient/src/resilient/evaluation/metrics.py) `compute_run_metrics` | Permanent failure with `expected_observers={"r0","r1","r3"}` and zero confirmations. | `undetected_failure_observer_pairs == 3`. | Incremented by `1` instead of `len(inc.expected_observers)` (unit mismatch). | Changed `undetected_count += 1` to `undetected_count += len(inc.expected_observers)`. Tested in `test_d8_d9_d13_metrics_holm_and_baseline_matching`. |
| **D9** | Medium | [reports.py](file:///home/biswa/Projects/Resilient/src/resilient/evaluation/reports.py) `generate_report` | Generate report with multiple pairwise comparisons across scenarios/detectors. | Report Holm-Bonferroni adjusted p-values (`p_adjusted_holm`) alongside raw p-values. | Raw unadjusted p-values only (`holm_bonferroni` existed in `statistics.py` but was unused in reports). | Applied `holm_bonferroni` across all valid pairwise tests in `summary.json` and `report.md`. Tested in `test_d8_d9_d13_metrics_holm_and_baseline_matching`. |
| **D13** | Low-Medium | [aggregation.py](file:///home/biswa/Projects/Resilient/src/resilient/evaluation/aggregation.py) `attach_baseline_degradation` | Pass DataFrame with multiple `num_robots` or `detector` values sharing `(algorithm, seed)`. | Match baseline per `(algorithm, detector, num_robots, seed)`. | Averaged baseline TCR across distinct `num_robots` and `detector` values. | Dynamically includes `detector`/`num_robots` in merge key when multi-valued. Tested in `test_d8_d9_d13_metrics_holm_and_baseline_matching`. |
| **D14** | High | [decision_engine.py](file:///home/biswa/Projects/Resilient/src/resilient/agents/decision_engine.py) `_handle_task_update` & `_check_peer_task_reallocation` | Run `reconnection` under `range` + `gilbert_elliott` + `bandwidth` + `ttl=3`; receive `TASK_UPDATE(release, epoch=1)` for locally `UNASSIGNED` task. | Update epoch idempotently without crashing. | Raised `InvalidTaskTransitionError: Illegal task state transition: UNASSIGNED -> UNASSIGNED`. | Guarded both call sites with `if lt.state != TaskState.UNASSIGNED:`. Caught and verified by `test_d2_inflight_messages_dropped_on_isolation_and_conservation`. |
| **D15** | Low | [dashboard.py](file:///home/biswa/Projects/Resilient/src/resilient/visualization/dashboard.py) | Render dashboard via Streamlit 1.69 `AppTest`. | No deprecation warnings. | Emitted 19 deprecation warnings for `use_container_width=True` (removed after 2025-12-31). | Replaced with `width="stretch"`; verified `warnings=0` via `AppTest`. |
| **D16** | Low-Medium | [dashboard.py](file:///home/biswa/Projects/Resilient/src/resilient/visualization/dashboard.py) Page 8 | Open Page 8 when alphabetically first CSV (`detector_suite`) has only 1 `algorithm`. | Auto-select a comparison column with ≥2 distinct values. | Defaulted to `algorithm` (1 level), leaving statistical table empty (`dataframes=0`). | Auto-selects first column among `(algorithm, detector, reallocation_policy)` with ≥2 unique values (`dataframes=1`). |

Also fixed in [partitions.py](file:///home/biswa/Projects/Resilient/src/resilient/communication/partitions.py) `PartitionManager.set_partition`: overlapping robot IDs across partition groups now raise `ValueError` instead of silently letting the last group win (tested in `test_d2_inflight_messages_dropped_on_isolation_and_conservation`).

### Documented Design Nuances & Non-Fixed Observations

| ID | Severity | Location | Observation & Proposed Future Refinement |
| --- | --- | --- | --- |
| **D12** | Medium | [scenarios.py](file:///home/biswa/Projects/Resilient/src/resilient/experiments/scenarios.py) | Default Scenario A–G settings (8–10 robots, 20–30 tasks, cost 6–16, faults at tick 60–80, 100×100 arena) saturate at `TCR = 1.0000`, making TCR comparisons degenerate. Hardened parameters (120×120 world, cost 12–26, 40% deadlines, fault at tick 30) were used in the 20-seed audit without silently altering defaults. **Proposal:** Add an explicit `difficulty` preset in future scenario versions. |
| **O1** | Low-Medium | [cbba.py](file:///home/biswa/Projects/Resilient/src/resilient/coordination/cbba.py) `_purge_invalid_tasks` | Completing `path[0]` calls `_remove_single_task`, which resets the remaining bundle tail (`t1..t4`) to `None`. This is safe under CBBA re-bidding, and differs from retaining un-outbid planned tasks in static CBBA; empirically contributes to CBBA's higher `reassignment_count` (10.85 vs Greedy 0.30 in baseline) and slower `reconnection` MCT (195.15 vs 169.20). **Proposal:** Study tail-retention vs full-tail-release as an explicit ablation flag. |
| **O2** | Low-Medium | [decision_engine.py](file:///home/biswa/Projects/Resilient/src/resilient/agents/decision_engine.py) `stale_yields` | Periodic `RECONCILE_SYNC` emits `stale_yields` on *both* genuine post-isolation stale overrides and same-epoch ownership tie-breaks during active CBBA bidding (`~71.6` even in `permanent_failure` with no reconnect!). **Proposal:** Split counter into `same_epoch_reconcile_yields` and `higher_epoch_stale_yields`. |
| **O3** | Low | [network.py](file:///home/biswa/Projects/Resilient/src/resilient/communication/network.py) `send_batch` | Logical broadcasts expand to all `N-1` targets before topology checking, counting unreachable non-neighbors in `total_sent` and `lost_range` (so `ring` reports 128,931 "hops sent" vs `full`'s 60,705 at 20 robots). Also, messages deposited in an alive robot's inbox on tick `t-1` before `ROBOT_FAILURE` at tick `t` remain counted as buffer-level `total_delivered`. **Proposal:** Add a separate `radio_tx_count` metric distinct from `attempted_pair_hops`. |
| **O4** | Low | [cbba.py](file:///home/biswa/Projects/Resilient/src/resilient/coordination/cbba.py) vs Choi et al. (2009) | Full 17-row Table I matches Choi, Brunet & How (2009) for fixed equal-epoch bids (with documented lexicographic `robot_id` tie-break within `TIE_EPS=1e-9`). Convergence holds in multi-hop line topology (`D=3`, regression-tested). Online dynamic extensions (epoch bumps, tombstones, relative `tau_rel` anchor, optional `IN_PROGRESS` locking) deviate explicitly from static Choi et al. (2009) as documented in [ALGORITHMS.md](file:///home/biswa/Projects/Resilient/docs/ALGORITHMS.md). |

---

## 3. Subsystem Audit Summary

- **Architecture vs Implementation:** Acyclic layering matches [ARCHITECTURE.md](file:///home/biswa/Projects/Resilient/docs/ARCHITECTURE.md). Strict agent locality passes automated attribute-graph inspection (`SimulationEngine`, `World`, `TaskManager`, and sibling `RobotAgent` never leak).
- **CBBA vs Choi, Brunet & How (2009):** Verified all four Table I row groups (`z_kj ∈ {k, i, None, m}`), cascading bundle release on outbid, and multi-hop line convergence (`diameter = 3`). Fixed `D1` (epoch override unlocking).
- **Communication Models:** Conservation invariant `total_sent == total_delivered + total_lost + in_flight_count` holds exactly under combined `range + gilbert_elliott + bandwidth + ttl + partition`. Gilbert-Elliott empirical drop rate over 30,000 samples matched theoretical steady state (`0.3261` ± `0.03`) with mean burst run length > `1.8×` matched-rate Bernoulli. Fixed `D2` (in-flight drops on isolation/partition) and `D14` (release crash under loss).
- **Failure Detection:** Fixed `D3` (out-of-order heartbeat loss reconciliation & IAT preservation) and `D4` (stale indirect overwrite & pre-crash resurrection). Confirmed partition/isolation ambiguity empirically (see Section 5).
- **Task Reconciliation & Leases:** Fixed `D5` (release clearing `active_task_id`) and `D6` (same-epoch `LEASE_RENEW` hijack). Duplicate completions are explicitly recorded and never silently overwritten. Note that `duplicate_assignment_events` tracks simultaneous `active_task_id` conflicts (not unstarted bundle overlap).
- **Metrics, Statistics & Fairness:** `fd_fpr`, `fd_fdr`, `fd_fnr`, and `false_failure_declaration_count` are mathematically distinct and unit-tested. Fixed `D8`, `D9` (Holm-Bonferroni in reports), and `D13`. Common Random Numbers (`SeedSequence.spawn`) guarantee identical initial task catalogs, robot positions, and capabilities across algorithms/detectors (confirmed by `test_reproducibility_and_crn_fairness`). Note that stochastic packet-loss consumption naturally diverges once algorithms emit different numbers of messages.

---

## 4. Streamlit Dashboard Smoke Test

- **Programmatic `AppTest` harness (`streamlit.testing.v1.AppTest`):** **PASS** across all 8 pages (`1. Simulation Overview`, `2. Live Robot Map`, `3. Task Allocation`, `4. Communication Network`, `5. Failure Detection`, `6. Recovery & Reconciliation`, `7. Experiment Results`, `8. Algorithm Comparison`), `Step` (`Tick 0 -> 2`), and `Apply Config & Reset` (`network_partition` / `greedy`). After fixing `D15` and `D16`, Page 8 ran with `warnings=0`, `dataframes=1`, zero exceptions.
- **Interactive Chrome browser test:** **NOT PERFORMED** — `browser` subagent could not attach to Chrome:
  > `Could not find DevToolsActivePort for chrome at /home/biswa/.config/google-chrome/DevToolsActivePort`
  Visual rendering fidelity, mouse drag/zoom on Plotly canvases, and real-time `Start`/`Pause` auto-rerun cadence remain unverified in a live browser.

---

## 5. 20-Seed Hardened Experiments

All runs used `8 robots, 28 tasks, 120×120 arena, 260 ticks, cost ∈ [12, 26], deadline_fraction=0.40 (75–200 ticks), seeds 0..19` (fault onset at tick `30`). Exact outputs reside in `experiments/results/val_20seed_*` and `experiments/analysis/val_20seed_*`.

### 5.1 Suite 1 — CBBA vs Greedy (240 trials, `detector=fixed`, `policy=wait_until_confirmed`)

| Scenario | Metric | CBBA Mean (95% Boot CI) | Greedy Mean (95% Boot CI) | Diff (C−G) | Test | Raw `p` | `p_holm` | Effect Size |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `baseline` | TCR | 0.9911 [0.9821, 0.9982] | 0.9607 [0.9357, 0.9804] | +0.0304 | Wilcoxon | 0.0169 | 0.0169 | `r_rb = 1.00` |
| `random_loss (0.35)` | TCR | 0.9964 [0.9911, 1.0000] | 0.9714 [0.9536, 0.9857] | +0.0250 | Wilcoxon | 0.0030 | 0.0111 | `r_rb = 1.00` |
| `bursty_loss (GE)` | TCR | 0.9946 [0.9857, 1.0000] | 0.9661 [0.9500, 0.9821] | +0.0286 | Wilcoxon | 0.0040 | 0.0111 | `r_rb = 1.00` |
| `temp_disconnect` | TCR | 0.9893 [0.9821, 0.9964] | 0.9518 [0.9268, 0.9750] | +0.0375 | Wilcoxon | 0.0028 | 0.0111 | `r_rb = 1.00` |
| `permanent_failure` | TCR | 0.9857 [0.9786, 0.9929] | 0.9411 [0.9125, 0.9643] | +0.0446 | Wilcoxon | 0.0018 | 0.0101 | `r_rb = 1.00` |
| `reconnection` | TCR | 0.9804 [0.9696, 0.9911] | 0.9482 [0.9304, 0.9661] | +0.0321 | Wilcoxon | 0.0017 | 0.0101 | `r_rb = 1.00` |
| `reconnection` | MCT (ticks) | 195.15 [189.70, 199.80] | 169.20 [159.60, 179.45] | +25.95 | Paired *t* | 4.0e-5 | 0.00024 | `d_z = +1.19` |
| `baseline` | Msgs/task | 430.18 [421.96, 439.10] | 280.25 [275.95, 284.33] | +149.93 | Paired *t* | 1.5e-17 | 4.4e-17 | `d_z = +6.78` |
| `reconnection` | Consistency | 0.7319 [0.7247, 0.7386] | 0.8589 [0.8453, 0.8714] | −0.1270 | Paired *t* | 2.1e-12 | 1.0e-11 | `d_z = −3.54` |
| `baseline` | Reassigns | 10.85 [9.10, 12.80] | 0.30 [0.10, 0.55] | +10.55 | Wilcoxon | 8.7e-5 | 0.00017 | `r_rb = 1.00` |

**Interpretation & Statistical Limitations:** Neither algorithm dominates across all axes. Under this configuration, CBBA achieved higher TCR (`+2.5` to `+4.5` percentage points; Shapiro-Wilk strongly rejected normality of TCR diffs, so non-parametric Wilcoxon was selected), while Greedy used **35–42% fewer messages/task**, exhibited **lower reassignment churn**, **higher mean consistency**, and **faster MCT on `reconnection`** (`−25.95` ticks). Note: `TCR` remained near ceiling (`0.94–0.996`) with overlapping CIs between `baseline` and `random_packet_loss`; do **not** generalize these findings beyond the tested parameter regime without tougher deadline/battery sweeps and `O1` tail-retention ablations.

### 5.2 Suite 2 — Failure Detectors (360 trials, `CBBA`, 20 seeds)

| Scenario | Detector | `fd_fpr` Mean (95% CI) | False Decls Mean | `fd_fnr` Mean | Detect Delay (ticks) | Dup Compl Mean | TCR Mean | Msgs/task |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bursty_packet_loss` | `immediate` | 0.1664 [0.1600, 0.1725] | 260.35 | — | — | 0.25 | 0.9268 | 866.4 |
| `bursty_packet_loss` | `adaptive_ewma` | 0.0417 [0.0396, 0.0439] | 78.35 | — | — | 0.20 | 0.9679 | 565.9 |
| `bursty_packet_loss` | `phi_accrual` | 0.0340 [0.0316, 0.0361] | 59.75 | — | — | 0.05 | 0.9714 | 532.9 |
| `bursty_packet_loss` | `fixed` | 0.0009 [0.0006, 0.0012] | 1.15 | — | — | 0.00 | 0.9946 | 417.0 |
| `bursty_packet_loss` | `consensus` | 0.0000 [0.0000, 0.0000] | 0.00 | — | — | 0.00 | 0.9929 | 568.9 |
| `bursty_packet_loss` | `classifier` | 0.0000 [0.0000, 0.0000] | 0.00 | — | — | 0.00 | 0.9964 | 482.3 |
| `temporary_disconnection` | `immediate` | 0.1298 | 14.00 | — | — | 4.80 | 0.9893 | 441.4 |
| `temporary_disconnection` | `phi_accrual` | 0.1298 | 14.00 | — | — | 4.80 | 0.9893 | 441.4 |
| `temporary_disconnection` | `adaptive_ewma` | 0.1279 | 14.00 | — | — | 4.90 | 0.9893 | 446.0 |
| `temporary_disconnection` | `fixed` | 0.0817 | 14.00 | — | — | 4.50 | 0.9893 | 429.0 |
| `temporary_disconnection` | `consensus` | 0.0553 | 7.00 | — | — | 4.70 | 0.9893 | 488.1 |
| `temporary_disconnection` | `classifier` | 0.0553 | 7.00 | — | — | 4.70 | 0.9893 | 482.8 |
| `permanent_failure` | `immediate` | 0.0000 | 0.00 | 0.0261 | 6.0 | 0.00 | 0.9911 | 396.2 |
| `permanent_failure` | `phi_accrual` | 0.0000 | 0.00 | 0.0261 | 6.0 | 0.00 | 0.9911 | 396.2 |
| `permanent_failure` | `adaptive_ewma` | 0.0000 | 0.00 | 0.0348 | 8.0 | 0.00 | 0.9929 | 395.6 |
| `permanent_failure` | `consensus` | 0.0000 | 0.00 | 0.1130 | 26.0 | 0.00 | 0.9875 | 438.0 |
| `permanent_failure` | `classifier` | 0.0000 | 0.00 | 0.1130 | 26.0 | 0.00 | 0.9875 | 434.5 |
| `permanent_failure` | `fixed` | 0.0000 | 0.00 | 0.2435 | 56.0 | 0.00 | 0.9857 | 390.4 |

**Critical Caveat:** This compares default operating points (`adaptive_min_timeout=12`, `phi_confirm=6.0`, `fixed=60` ticks), **not** ROC/equal-latency curves. `adaptive_ewma` and `phi_accrual` reacted much faster on `permanent_failure` (`6–8` ticks vs `fixed` `56` ticks), which directly explains why their short effective timeouts suffered far more false declarations under Gilbert-Elliott bursts starting from a clean `GOOD` channel! Meanwhile, `consensus`/`classifier` eliminated burst false positives completely (at +16–36% message overhead vs `fixed`), yet still incurred `7.0` false declarations on `temporary_disconnection` because the 7 connected peers agreed `r3` was unreachable.

### 5.3 Suite 3 — Reallocation Policies (160 trials, `CBBA`, `detector=fixed`, 20 seeds)

| Scenario | Policy | TCR Mean | MCT Mean | Releases Mean | Lease Exp Mean | Dup Compl Mean (95% CI) |
| --- | --- | --- | --- | --- | --- | --- |
| `temporary_disconnection` | `immediate_on_suspect` | 0.9893 | 153.30 | 29.90 | 0.00 | 4.90 [4.55, 5.25] |
| `temporary_disconnection` | `lease_expiry` | 0.9875 | 153.25 | 4.20 | 4.20 | 4.55 [4.20, 4.90] |
| `temporary_disconnection` | `wait_until_confirmed` | 0.9893 | 152.55 | 4.20 | 0.00 | 4.50 [4.20, 4.85] |
| `temporary_disconnection` | `conservative_hold` | 0.9893 | 153.75 | 4.20 | 0.00 | 4.60 [4.25, 4.95] |
| `permanent_failure` | `immediate_on_suspect` | 0.9946 | 156.00 | 9.45 | 0.00 | 0.00 |
| `permanent_failure` | `lease_expiry` | 0.9857 | 155.85 | 3.20 | 2.85 | 0.00 |
| `permanent_failure` | `wait_until_confirmed` | 0.9857 | 156.00 | 3.50 | 0.00 | 0.00 |
| `permanent_failure` | `conservative_hold` | 0.9875 | 157.30 | 3.50 | 0.00 | 0.00 |

`immediate_on_suspect` triggered **7.1×** more task releases on `temporary_disconnection` (`29.90` vs `4.20`) with overlapping completion-time CIs. Under `detector=fixed`, `wait_until_confirmed`, `lease_expiry`, and `conservative_hold` behaved similarly because lease expiry (`45+10=55` ticks) nearly coincided with `confirmed_fail_timeout=60`.

---

## 6. Topology Memory & Runtime Profiling (Fresh Subprocesses)

Measured with one clean Python subprocess per configuration (`CBBA`, `200 ticks`, `seed=42`, `range=45.0`, `k=3`):

| Robots | Tasks | Topology | Wall Time | Peak RSS | Attempted Hops | Delivered | `lost_range` | TCR | Final Consistency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 30 | `full` | 1.248 s | 208.90 MB | 14,040 | 14,040 | 0 | 1.00 | 1.00 |
| 10 | 30 | `range` | 1.191 s | 208.90 MB | 17,311 | 11,282 | 6,029 | 1.00 | 1.00 |
| 10 | 30 | `k_nearest` | 1.003 s | 208.90 MB | 18,002 | 8,370 | 9,632 | 1.00 | 1.00 |
| 10 | 30 | `ring` | 0.719 s | 208.90 MB | 19,042 | 4,356 | 14,686 | 1.00 | 1.00 |
| 20 | 60 | `full` | 8.950 s | 214.57 MB | 60,705 | 60,705 | 0 | 1.00 | 1.00 |
| 20 | 60 | `range` | 7.163 s | 211.17 MB | 76,996 | 45,974 | 31,022 | 1.00 | 1.00 |
| 20 | 60 | `k_nearest` | 4.321 s | 208.90 MB | 94,554 | 20,438 | 74,116 | 1.00 | 1.00 |
| 20 | 60 | `ring` | 3.199 s | 208.90 MB | 128,931 | 13,850 | 115,073 | 1.00 | 1.00 |

Note: Standalone `20r/60t/200t full` runs in **8.95 s** (vs 24.95 s earlier under `pytest --cov` line tracing). Sparse topologies (`ring`, `k_nearest`) cut wall time by **2.1–2.8×** at 20 robots while keeping RSS flat near `209 MB`.

---

## 7. Final Validation Classification

### Engineering Verified
- Acyclic layered architecture, strict agent locality (no global/sibling references), Pydantic config validation, JSONL event I/O.
- CBBA Table I resolution, cascading bundle release, deterministic tie-breaks, epoch override lock release (`D1`), and multi-hop line convergence.
- Communication conservation invariant (`sent == delivered + lost + in_flight`), Bernoulli & Gilbert-Elliott statistics (steady state & burst length), latency reordering, bandwidth priority eviction, TTL expiration, overlapping partition rejection, and in-flight isolation drop (`D2`).
- Heartbeat out-of-order reconciliation (`D3`), monotonic indirect liveness & pre-crash resurrection guard (`D4`), reconciliation owner-release yielding (`D5`), same-epoch `LEASE_RENEW` safety (`D6`), and loss-tolerant release guard (`D14`).
- Exact separation of FPR, FDR, FNR, false declaration count, undetected observer pairs (`D8`), Holm-Bonferroni adjustment (`D9`), baseline degradation matching (`D13`), and cross-process bit-identical reproducibility (`identical=True`).
- Sequential memory-bounded execution (`209–215 MB` fresh-process RSS at 10–20 robots across all 4 topologies).
- Programmatic Streamlit `AppTest` execution across all 8 pages and controls (`warnings=0`, zero exceptions).

### Engineering Partially Verified
- Real browser interactive QA (Chrome remote debugging unavailable; visual Plotly layout, drag/zoom, and live `Start`/`Pause` rerun cadence not manually verified).
- Long-horizon (>1000 ticks), large-fleet (>30 robots), obstacle-heavy A\* navigation, battery-depletion shutdowns, and graceful low-battery handoff flows have unit/targeted coverage but not large-scale 20-seed stress sweeps.
- Metric taxonomy refinements `O2` (`same_epoch_reconcile_yields` vs `higher_epoch_stale_yields`) and `O3` (`radio_tx_count` vs `attempted_pair_hops`) are logged, not yet separated.

### Scientifically Validated
- **Multi-objective trade-offs (scoped to tested 8r/28t hardened setup only):** Under matched-seed 20-trial runs, CBBA attained higher TCR while Greedy used fewer messages/task, lower reassignment churn, higher mean consistency, and faster MCT on `reconnection`.
- **Empirical confirmation of theoretical caveats:**
  - Clean isolation/partition ambiguity remains unresolved by quorum consensus alone (7.0 false declarations on `temporary_disconnection`).
  - Short-minimum adaptive/accrual timeouts (`adaptive_ewma`, `phi_accrual`) can produce higher burst FPR than a long fixed timeout (`60` ticks) when bursts follow clean `GOOD` intervals.
  - Eager `immediate_on_suspect` reallocation increases task-release churn `7.1×` over confirmation/lease/hold policies under temporary disconnection.

### Still Requiring Research
- Equal-detection-delay **ROC / precision-recall Pareto sweeps** comparing `fixed`, `adaptive_ewma`, `phi_accrual`, `consensus`, and `classifier` fairly across Gilbert-Elliott burst lengths and heavy-tail delays.
- Harder non-saturated regimes (`TCR ∈ [0.4, 0.85]`, strict battery depletion, heterogeneous capability bottlenecks, asymmetric partial outages).
- CBBA bundle-tail retention ablation (`O1`: keeping un-outbid tail tasks on completion vs resetting them).
- Designing and experimentally evaluating communication-aware task allocators (`ExperimentalAllocatorBase`) and richer evidence-based failure classifiers distinguishing symmetric partitions from correlated node failures.

