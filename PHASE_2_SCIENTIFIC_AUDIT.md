# RESILIENT — Phase 2 Scientific Audit

Coordinator synthesis of five independent read-only audit workstreams (`Agent 1` CBBA, `Agent 2` Engine, `Agent 3` Metrics, `Agent 4` Determinism/Replay, `Agent 5` Independent Verification), approved remediation changes, regression tests, and remaining scientific/engineering risks.

> **Stop condition:** This phase stops before Phase 3. No historical experiment files under `experiments/results/` or `experiments/analysis/` were modified. No new coordination algorithms, failure detectors, 3D/Gazebo features, or UI redesigns were introduced.

---

## 1. Executive Summary & Phase 2 Workstream Matrix

| Workstream | Agent | Pre-Fix Scope Verified | Primary Outcome |
|---|---|---|---|
| **CBBA Algorithm Correctness** | Agent 1 | `test_cbba_and_greedy.py` (`5/5`); Table I 17 cells; DMG & static cycle search; `O1` ablation | All 17 Table I cells faithful; **CRITICAL** false DMG claim + exact period-4 cycle (`A1-D1`); fixed `A1-D2/D3/D4/D8/D6/D7/D9/D10`; updated `docs/ALGORITHMS.md` (10 discrepancies). |
| **Simulation Engine Correctness** | Agent 2 | `test_network.py`, `test_foundation.py` (`10/10`); full tick-order trace | Recording independence verified; fixed `A2-D1/D2/D3/D4/D5/D6/D9/D10/D11/D12/D13` (incl. reboot-window bug caught by new Phase 2 test). |
| **Metrics Integrity (`O2`, `O3`)** | Agent 3 | `test_simulation_and_evaluation.py` (`6/6`); 67-key dictionary + new keys | Fixed `M1` double-count, `M2`/`O2` split yields + tick-1 `RECONCILE_SYNC` storm, `M3`/`O3` 4 exact conservation identities, `M4/M5/M6/M7/M8/M9/M10/M11/M12/M14/M15/M16/M17/M18/M19`. |
| **Determinism & Replay** | Agent 4 | `11/11` `PYTHONHASHSEED` matrix; `10/10` recording neutrality; `snapshot_interval=1/2/5` benchmarks | Fixed `new_event_count`, `sim_config_hash()` `--resume` dedup + manifest merge, `events_up_to()`, `assignment_consistency` jump, `dropped_frame_count`, `schema_version=1` + hash check, `phi_value`/`evidence_missing`, `load_replay` sync/rollback, final-tick snapshot. |
| **Independent Verification** | Agent 5 | `61/61` non-perf pytest; `V1`–`V9` probes; 20-run adversarial fuzz (15 Suite A + 5 Suite B) | Inv 1, 2, 4, 5, 6, 7, 8, 9 held `20/20`; `V2/V5/V7=PASS`, `V1/V3/V4/V6/V8/V9=PARTIAL`; fixed tombstone gossip sync (`inv3_completed_mismatch`), `RECONCILE_SYNC(EXPIRED)`, `force_yield_task` bundle cap, `V4` race & battery check, lease/owner drift. |

---

## 2. `A1-D1` — Critical Theoretical Correction: DMG & Period-4 Limit Cycle

Previously, `docs/ALGORITHMS.md:29,37,124` claimed that strict Diminishing Marginal Gain (DMG) holds at `cbba_travel_cost_weight = 0.0`. Agent 1 disproved this directly against `CBBAAllocator`:

- **Strictly CBBA-buildable DMG violation** (`discount_factor=0.995`, `cbba_travel_cost_weight=0.0`, `pos=(0,0)`, `speed=1`, `work_rate=1`, no deadlines, no battery constraint):
  - `t0=(14.24, 34.58, prio=8.59, cost=5.5)`, `t1=(27.03, 18.68, prio=9.19, cost=22.5)`, `t2=(13.05, 35.54, prio=7.77, cost=1.77)`
  - `c(t2 | [t1]) = 53.8488 < c(t2 | [t0, t1]) = 61.7017` (**+7.8529 violation**); single-bundle non-monotone bids `y = [66.246, 44.361, 46.469]`.
- **Exact period-4 full-state infinite cycle** (`round 3 == round 7`, full clique, zero loss, zero latency, `R=3, T=6, L=4, discount_factor=0.995, cbba_travel_cost_weight=0.0, enforce_deadlines=False, enforce_battery_constraint=False`):
  - `r0=(31.133655616204308, 19.779295507081606)`, `r1=(44.36933267259761, 24.754194933291174)`, `r2=(48.35820708872799, 22.43119613004873)`
  - `t0=((2.894964676262679, 30.951148869119987), prio=5.115237442031045, cost=11.955366208449883)`
  - `t1=((29.052675838337297, 38.16899246980488), prio=5.171056513042693, cost=22.968068603055077)`
  - `t2=((51.263163799168574, 49.66780098791698), prio=4.032284017649448, cost=8.227832436202823)`
  - `t3=((51.49710323000076, 13.508625409126518), prio=1.6841245527782989, cost=13.82913661732599)`
  - `t4=((22.13557237509772, 47.99113419314354), prio=6.084841897898373, cost=20.32846486047333)`
  - `t5=((45.1438339780202, 44.452600688487955), prio=3.6185547056055696, cost=3.1226994046642345)`
- At `cbba_travel_cost_weight = 1.0`, **23/600** random static trials (**3.8%**) failed to converge in 40 rounds; deadlines alone produced DMG violation `1.8327`.
- **Phase 2 resolution:** Corrected [docs/ALGORITHMS.md](file:///home/biswa/Projects/Resilient/docs/ALGORITHMS.md) and encoded the exact counterexample as `@pytest.mark.xfail(strict=True)` in `test_cbba_dmg_period4_cycle_documented`. **No** monotone bid cap was added unilaterally because it changes baseline CBBA auction semantics; **global optimality and unconditional static convergence are NOT guaranteed.**

---

## 3. Resolution of `O1`, `O2`, and `O3`

### `O1` — CBBA Bundle-Tail Reset on Removal
- **Pure ablation (Agent 1, 20 seeds, 5r/15t, `lock=True`, `<=200` ticks):**
  - `reset` (default): makespan `66.0`, churn `13.2`, dual ticks `26.05`, dist `325.8`, tail dropped `21.0`.
  - `retain_stale`: makespan `65.5`, churn `12.5`, dual ticks `20.5`, dist `315.8`.
  - `retain_refresh_on_remove`: makespan `64.75`, churn `11.05`, dual ticks `20.3`, dist `318.8`.
  - Continuous every-tick refresh (10 seeds, confounded comparison): dropped churn `10.5 → 4.2` and dual ticks `21.1 → 6.9`, showing most reduction came from continuous refresh rather than suppressing tail reset.
- **Decision:** Fixed `A1-D3` (`_remove_single_task` preserves `_active_locked_task`), fixed Step 5 post-completion `_sync_local_tasks_from_allocator()` and same-epoch lease removal to eliminate drift, kept default tail-reset documented in `docs/ALGORITHMS.md`, and deferred adding an ablation flag to Phase 3 (avoiding unrequested config flags in Phase 2).

### `O2` — Mixed `stale_yields` Semantics
- **Root causes found:**
  1. `DecisionEngine._apply_reconciliation()` double-incremented `stale_yields` and double-emitted `STALE_ASSIGNMENT_YIELDED` when `action == "yield_stale"` and `winning_owner is None` (**M1**).
  2. `self._last_reconcile_tx = -10**9` triggered `RECONCILE_SYNC` at **tick 1** mid-auction: pre-fix `cbba:baseline` logged `57/57` `reconcile_same_epoch` yields (`45` non-active) vs `0` for `greedy` (**M2**).
  3. `CBBAAllocator.handle_message()` / `GreedyAllocator.handle_message()` `ek > ei` overrides emitted zero `STALE_ASSIGNMENT_YIELDED` events.
- **Resolution:** Fixed **M1** (`and outcome.winning_owner is not None`), changed `_last_reconcile_tx = 0`, emitted `cause="allocator_higher_epoch"` on allocator higher-epoch loss of self ownership, tagged every `STALE_ASSIGNMENT_YIELDED` with `cause` + `was_active`, and exported 7 disjoint `stale_yield_*` counters while preserving legacy `stale_yield_events`. Note: Phase 1C test `test_v6_partial_connectivity_permanent_failure_and_partition` exposed that removing the tick-1 `RECONCILE_SYNC` storm let `r2` finish its last task at tick 60 before `permanent_failure`'s default `tick=62` death; test pinned failure to `tick=25` to keep exercising genuine mid-task failure recovery.

### `O3` — `total_sent` / `NetworkStats` Accounting
- **Root causes found:** Failed senders and self-unicasts entered `BandwidthLimiter` before filtering; `bw_dropped` expanded broadcasts across unreachable/failed targets; `delivery_ratio` conflated partitions, failed targets, and horizon `in_flight` messages (`cbba:reconnection` lossless `0.7841`, `greedy:reconnection` `0.7325`).
- **Resolution:** Filtered `sender_id in failed_ids` and self-unicast before `BandwidthLimiter`, fixed `drop_tail` `break`, split `at_send` vs `at_delivery` for `lost_receiver_failed` and `lost_partition`, added `radio_tx_*`, `enqueued_pair_hops`, `messages_in_flight_at_end`, `bytes_in_flight_at_end`, `unreachable_at_send`, `unreachable_attempts`, `reachable_delivery_ratio`, `channel_delivery_ratio`, and radio/delivered overhead metrics while preserving legacy keys and enforcing all 4 exact conservation identities. Fixed same-tick `priority` BW false `out_of_order_deliveries` and `bandwidth.begin_tick()` in `network.reset()`.

---

## 4. Complete Defect Disposition Table

### Fixed & Covered by Phase 2 Regression Tests
- **CBBA / Greedy / `AssignmentManager`:** `A1-D2` (non-FIFO stale-sender guard inside `ek == ei`), `A1-D3` (`_remove_single_task` preserves `_active_locked_task` + lock refreshed before Step 1 & after Step 5 `IN_PROGRESS`), `A1-D4` (`force_yield_task` respects `max_bundle_size`, lock & `-math.inf` standalone bid fallback), `A1-D6` (Greedy refreshes `_claim_costs`), `A1-D7` (Greedy releases infeasible `cost=inf` task), `A1-D8` (completed-tombstone guard in `notify_task_released` for CBBA & Greedy), `A1-D9` (Greedy `force_yield_task` clears old belief + local epoch bump reset + dead line removed), `A1-D10` (`AssignmentManager.set_owner` ignores stale `epoch < rec.epoch`), `("", 0)` immortal tombstone guard in `_purge_invalid_tasks`, CBBA `self._dirty = True` on local epoch bump, `_yielded_epochs.pop()` on `ek > ei`, CBBA `step()` tombstones `TaskState.COMPLETED` tasks, `CBBAAllocator.notify_task_completed` calls `ensure_task`.
- **Engine / Network / Partitions / Map:** `A2-D1` (motion battery depletion emits `BATTERY_DEPLETED` + `FailureIncident`), `A2-D2` (radio/work battery depletion triggers failure immediately), `A2-D3` (`ROBOT_RECOVERY` resets `FailureMonitor` + `HeartbeatTracker(origin_tick=tick)` and rejects depleted zero-battery recovery), `A2-D4` (`RECOVERING` preserved for 1 full tick), `A2-D5` (`HEAL_PARTITION` skips isolated nodes; `_start_recovery_incident` checks `can_communicate`), `A2-D6` (`set_partition(..., total_robots=...)`), `A2-D9` (failed-sender/self-unicast filtered pre-BW + `drop_tail` `break`), `A2-D10` (`INJECT_TASK` clears `mission_completion_tick` + `max(tick, spec.release_time)`; `stop_on_complete` emits `SIM_END`; `final_consistency` always updated in `run()`), `A2-D11` (`PACKET_LOSS_CHANGED` event + `TASK_STARTED` before single-tick completion), `A2-D12` (work battery drain clamped to remaining task cost), `A2-D13` (`GridMap` cell-crosshair thin-wall rasterization, A* diagonal corner-cut block, `step_toward` LOS check).
- **Metrics / Stats / Reports:** `M1`, `M2`/`O2`, `M3`/`O3`, `M4` (double-heal reset), `M5` (all-expired `mission_completion_time=None`), `M6` (`total_work_units`, `wasted_work_units`, `work_efficiency`), `M7` (`attach_baseline_degradation` full keying + `dropna=False`), `M8` (`generate_report` stratified pairwise comparisons), `M9` (`holm_bonferroni` NaN handling), `M10` (empty active tasks `consistency=None` & non-vacuous convergence), `M11` (`reconciliation_active_updates`), `M12` (`unique_lease_expirations`), `M14` (`duplicate_assignment_episodes`), `M15` (`jains([0..0])=None`, `workload_std` `n<2 -> None`, `workload_*_alive`), `M16` (set-difference `undetected_failure_observer_pairs` + `unrecovered_observer_pairs`), `M17` (finite effect sizes, `shapiro_p=None`/`levene_p=None` on constant groups, `len(a) != len(b)` guard, RFC-8259 JSON `allow_nan=False`), `M18` (`out_of_order_deliveries` same-tick BW fix + `bandwidth.begin_tick()` in `reset()`), `M19` (expanded `DEFAULT_METRIC_COLUMNS` + `"scenario"` guard).
- **Cross-Component (`V1`–`V9` follow-ups):** Tombstone gossip sync into `local_tasks` (preserves `EXPIRED`, fixes `inv3_completed_mismatch`), `RECONCILE_SYNC(EXPIRED)` full cleanup, `V4` handoff affordability check (`enforce_battery_constraint=True`) & `cbba_before_handoff_ack` race completion, `V1` same-epoch `owner is None` lease removal & post-Step-5 sync.
- **Determinism & Replay:** See [PHASE_2_REPRODUCIBILITY_REPORT.md](file:///home/biswa/Projects/Resilient/PHASE_2_REPRODUCIBILITY_REPORT.md) §5.

### Documented / Deferred (NOT Changed in Phase 2)
| Item | Status | Reason / Phase 3 Action |
|---|---|---|
| `A1-D1` uncapped DMG & period-4 cycle | Documented (`xfail(strict=True)`) | Adding monotone bid capping changes CBBA auction semantics; evaluate explicitly in Phase 3. |
| `A1-D5` same-epoch dual ownership with `cbba_lock_in_progress=True` | Documented in `docs/ALGORITHMS.md` | Inherent trade-off of non-preemptive execution lock vs permanent ownership. |
| `O1` tail-retention ablation flag | Documented | Keep default tail reset; add optional `cbba_retain_tail_on_removal` flag only if Phase 3 runs that ablation. |
| `V6` staggered heartbeats & 2-robot teams before `unreachable_timeout` | Deferred | Unanimity fix covers simultaneous silence for `>=3` robots; staggered-heartbeat quorum needs design review so partial-connectivity reassignment is not over-suppressed. |
| `V8` `EXPIRED` vs `COMPLETED` split terminal state across peers | Partially guarded | Local `EXPIRED` no longer flips to `COMPLETED`; `consensus.completed_tasks` remains separate from `EXPIRED` until a unified terminal-state tombstone is designed. |
| `V4` Suite B low-battery handoff acceptance (`0/125` under uniform drain) | Noted | Add targeted lossy-network accepted-handoff integration scenario with heterogeneous battery levels. |
| `A2-D7` `min_delay=0` 1-tick delivery floor / `ttl=0` | Documented | Phase 3 delivers before Phase 5 sends; changing schema/phase order would break causal `step()` semantics. |
| `A2-D8` `duplicate_completion_policy` ignored & `M13` `tm.reassignment_count` unused | Documented | Only `first_claim_wins` is active; deprecate or wire `TaskManager` hooks separately. |
| `A2-D14` `current_snapshot().tick` vs `trace.snapshots[-1].tick` | Documented | Pre-increment `0..T-1` vs post-increment `T`. |
| `M18` `deliver_due` skipping `topology.are_connected` & `drop_inboxes_for` not decrementing `total_delivered` | Documented | Minor edge; note explicitly when analyzing dynamic range/failure runs. |
| `M20` same-tick battery death vs `false_failure_declarations` & lost `HANDOFF_ACK` counter skew | Documented | Check end-of-tick `failed_after` in future refinement. |
| `TaskState.BLOCKED` unreachable; symmetric partitions; `SET_PACKET_LOSS` replaces GE/distance loss model | Documented | Scope constraints preserved. |
| Traffic-coupled `loss_rng` / `latency_rng` CRN | Documented | Initial scene CRN is strictly identical; hop-level CRN needs stateless hash RNG in Phase 3 if desired. |
| `peak_rss_mb` process-lifetime HWM | Documented | Subprocess per trial needed for exact per-trial peak RSS. |
| 6 Streamlit views still use `<= frame.tick` | Deferred | `ReplayRecording.events_up_to()` added; UI untouched in Phase 2. |
| No git commit/tag & no `LICENSE` | Awaiting user approval | `_git_commit_hash()` returns `None`; historical results untouched. |

---

## 5. Independent `V1`–`V9` Status After Phase 2 Fixes

- **Pre-fix independent audit (Agent 5):** `V2, V5, V7 = PASS`; `V1, V3, V4, V6, V8, V9 = PARTIAL` (due to `inv3_completed_mismatch` in 8/10 CBBA fuzz runs, `diag_bundle_exceeds_max` in 6/10 CBBA fuzz runs, `diag_lease_drift` & `diag_owner_drift_lt_alloc` in 10/10 CBBA runs, `RECONCILE_SYNC(EXPIRED)`, `V4` race/battery gaps, `V6` staggered/2-robot gaps, `V8` `EXPIRED`/`COMPLETED` split + latent `("", 0)`).
- **Post-fix status:** All `V1`, `V3`, `V4`, `V8` (except unified `EXPIRED` tombstone design), and `V9` defects exposed by Agent 5 are **fixed and regression-tested** in [test_phase2_scientific_correctness.py](file:///home/biswa/Projects/Resilient/tests/integration/test_phase2_scientific_correctness.py). **`V6` remains `PARTIAL`** for staggered heartbeats and 2-robot teams prior to `unreachable_timeout`.

---

## 6. Validation Results & Phase 3 Readiness

Canonical validation command: `.venv/bin/python scripts/validate.py`

- **Ruff lint:** `PASS in 0.03s` (`All checks passed!`)
- **Mypy type check:** `PASS in 0.20s` (`Success: no issues found in 83 source files`)
- **Pytest suite (full, incl. 4 performance benchmarks):** `PASS in 57.39s` (`80 passed, 1 xfailed in 55.65s`, `0` warnings; `xfail` is strict `test_cbba_dmg_period4_cycle_documented` documenting `A1-D1`).
- **Breakdown:** 65 prior tests (incl. Phase 0, 1A, 1B, 1C, V2 dashboard, performance benchmarks) + 16 new Phase 2 test cases in [test_phase2_scientific_correctness.py](file:///home/biswa/Projects/Resilient/tests/integration/test_phase2_scientific_correctness.py) (15 passing + 1 strict `xfail`).
- **Clean-checkout note:** Not re-run as a literal `git clone` because the repository still has 0 commits pending user approval (clean copied-checkout install was verified in Phase 0).

### Phase 3 Readiness Recommendation: **CONDITIONALLY READY**

RESILIENT's simulation engine, decentralized coordination safety invariants, metric accounting (`O2`, `O3`, `M1`–`M19`), replay integrity, and determinism are **substantially hardened** for Phase 3 experiments — **provided Phase 3 explicitly accounts for these preconditions:**

1. **Create an approved Git baseline commit/tag and choose a `LICENSE`** so every Phase 3 experiment records a real `git_commit` hash and supports clean `git clone` reproducibility.
2. **Do NOT claim global optimality or guaranteed CBBA convergence** (`A1-D1` period-4 cycle at default `cbba_travel_cost_weight = 0.0`, and `3.8%` cycling at `1.0`). Either compare algorithms empirically with convergence rates reported, or add an explicit monotone-bid-cap ablation flag in Phase 3.
3. **Use split `O2` yield counters and `O3` radio/reachable metrics** (never raw `stale_yield_events` or `delivery_ratio` alone) when comparing CBBA vs Greedy or across topologies.
4. **Re-run historical 20-seed suites into a new output directory** (preserving `experiments/results/val_20seed_*`) because Phase 2 fixes (`_last_reconcile_tx=0`, `A1-D2/D3/D4`, tombstone sync, `M1/M4/M5/M10/M15/M16`, `O2/O3`) legitimately alter run trajectories and metric definitions.
5. **Document `V6` staggered/2-robot limits, `O1` tail-reset default, traffic-coupled channel CRN, and `peak_rss_mb` HWM** in any Phase 3 experimental protocol.
