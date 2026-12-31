# RESILIENT — Phase 2 Metric Dictionary

Canonical dictionary of every evaluation metric exported by `compute_run_metrics()` in [metrics.py](file:///home/biswa/Projects/Resilient/src/resilient/evaluation/metrics.py) and helper metrics in [aggregation.py](file:///home/biswa/Projects/Resilient/src/resilient/evaluation/aggregation.py) / [statistics.py](file:///home/biswa/Projects/Resilient/src/resilient/evaluation/statistics.py) after Phase 2 fixes.

> **Legend:** **Inst/Cum** = Instantaneous/point-in-time, Cumulative over `[0, T-1]`, Mean of instantaneous samples, or Event timestamp. **Failed robots** = treatment of physically failed robots. **Duplicates** = treatment of duplicate assignments/claims/events. **Undefined** = exact returned value when denominator or sample is empty (`None`, never silently replaced with `0.0`).
>
> **Environment note:** Tick indices are 0-based (`0..duration_ticks-1`); `duration_ticks` in the output equals `engine.current_tick` (count of ticks executed).

---

## 1. Identifiers & Provenance (12 keys)

| Key | Source | Notes |
|---|---|---|
| `scenario` | `config.scenario_name` | Scenario identifier |
| `seed` | `config.seed` | Root `np.random.SeedSequence` seed |
| `config_hash` | `config.config_hash()` | 16-hex SHA-256 of full Pydantic JSON (incl. recording flags) |
| `sim_config_hash` | `config.sim_config_hash()` | 16-hex SHA-256 excluding `record_events`, `record_snapshots`, `snapshot_interval` (used by `BatchRunner --resume`) |
| `algorithm` | `config.coordination.algorithm.value` | `cbba` or `greedy` |
| `detector` | `config.failure_detection.detector.value` | `immediate`, `fixed`, `adaptive_ewma`, `phi_accrual`, `consensus`, `classifier` |
| `reallocation_policy` | `config.recovery.reallocation_policy` | `immediate_on_suspect`, `wait_until_confirmed`, `lease_expiry`, `conservative_hold` |
| `loss_model` | `config.communication.loss_model` | `none`, `bernoulli`, `gilbert_elliott`, `distance` |
| `bernoulli_loss` | `config.communication.bernoulli_loss` | Configured Bernoulli drop probability (note: even when `loss_model != "bernoulli"`) |
| `num_robots` | `len(engine.robot_ids)` | Total spawned robots |
| `num_tasks` | `len(engine.task_manager)` | Total tasks (initial + injected) |
| `duration_ticks` | `engine.current_tick` | Executed tick count (`0..duration_ticks-1`) |

---

## 2. Mission Performance & Work Efficiency (15 keys)

| Metric key | Formula (num / den) | Unit | Interval | Inst/Cum | Failed-robot treatment | Duplicate treatment | Undefined |
|---|---|---|---|---|---|---|---|
| `tasks_completed` | `|{t : t.state == COMPLETED}|` | tasks | `[0, ∞)` | Cum | Retains tasks completed prior to failure | Canonical 1 per task (`first_claim_wins`) | `0` |
| `tasks_expired` | `|{t : t.state == EXPIRED}|` | tasks | `[0, ∞)` | Cum | N/A | Terminal once | `0` |
| `task_completion_rate` | `len(completed) / len(tm)` | ratio | `[0, 1]` | Cum | N/A (`expired` remains in denominator) | Canonical 1 per task | `None` if `num_tasks == 0` |
| `mission_completion_time` | First `tick` where `all_non_expired_completed() and len(completed) > 0`; cleared on non-terminal `INJECT_TASK` (**M5**) | 0-idx tick | `[0, T-1]` | Event | N/A | Canonical completion | `None` if incomplete or 0 completed (all-expired) |
| `workload_mean` | `mean(c_r for r in robot_ids)` | tasks/robot | `[0, ∞)` | Cum | Includes failed robots (0s lower mean) | Canonical `completed_by` only | `0.0` if empty |
| `workload_std` | `std(c_r, ddof=1)` (**M15**) | tasks/robot | `[0, ∞)` | Cum | Includes failed robots | Canonical `completed_by` only | `None` if `num_robots < 2` |
| `workload_cv` | `workload_std / workload_mean` | ratio | `[0, ∞)` | Cum | Includes failed robots | Canonical `completed_by` only | `None` if `wl_std is None` or `wl_mean == 0` |
| `workload_jain_fairness` | `(Σc_r)² / (n · Σc_r²)` (**M15**) | index | `[1/n, 1]` | Cum | Includes failed robots | Canonical `completed_by` only | `None` if empty or all `c_r == 0` |
| `workload_mean_alive` | `mean(c_r for r in alive_ids)` (**M15**) | tasks/robot | `[0, ∞)` | Cum | Excludes physically failed robots | Canonical `completed_by` only | `None` if 0 alive |
| `workload_std_alive` | `std(c_r for r in alive_ids, ddof=1)` (**M15**) | tasks/robot | `[0, ∞)` | Cum | Excludes physically failed robots | Canonical `completed_by` only | `None` if `< 2` alive |
| `workload_cv_alive` | `workload_std_alive / workload_mean_alive` (**M15**) | ratio | `[0, ∞)` | Cum | Excludes physically failed robots | Canonical `completed_by` only | `None` if `std` or `mean` undefined/0 |
| `workload_jain_fairness_alive` | `(Σ_{alive} c_r)² / (n_alive · Σ_{alive} c_r²)` (**M15**) | index | `[1/n_alive, 1]` | Cum | Excludes physically failed robots | Canonical `completed_by` only | `None` if empty or all 0 |
| `total_work_units` | `Σ action.work_units` across all robot steps (**M6**) | work units | `[0, ∞)` | Cum | Includes work performed prior to failure | Counts duplicate/concurrent work | `0.0` |
| `wasted_work_units` | `max(0.0, total_work_units - Σ t.progress)` (**M6**) | work units | `[0, ∞)` | Cum | Includes abandoned/preempted/split-brain work | Includes non-owner & duplicate work | `0.0` |
| `work_efficiency` | `(Σ t.progress) / total_work_units` (**M6**) | ratio | `[0, 1]` | Cum | Penalized by abandoned work | Penalized by duplicate work | `None` if `total_work_units == 0` |
| `tasks_per_robot` | `{rid: count(completed_by == rid)}` (CSV: `tasks_per_robot_json`) | map | `[0, ∞)` | Cum | Includes failed robots | Canonical `completed_by` only | `{}` if 0 robots |

*(Note: 16 rows including `tasks_per_robot`.)*

---

## 3. Failure Detection & Recovery Detection (15 keys)

> **Definitions kept strictly distinct:** `fd_fpr = FP / (FP + TN)` (False Positive Rate), `fd_fdr = FP / (TP + FP)` (False Discovery Rate), `fd_fnr = FN / (TP + FN)` (False Negative Rate), and `false_failure_declaration_count` (discrete wrong `CONFIRMED_FAILED` transition count).

| Metric key | Formula (num / den) | Unit | Interval | Inst/Cum | Failed-robot treatment | Duplicate treatment | Undefined |
|---|---|---|---|---|---|---|---|
| `fd_tp`, `fd_fp`, `fd_fn`, `fd_tn` | Sum over ticks and `(obs ∈ alive, target ≠ obs)` of `(declared==CONFIRMED_FAILED, target∈failed)` | tick-pairs | `[0, ∞)` | Cum | Alive observers only; failed targets included | Tick-sampled state | `0` |
| `fd_fpr` | `fd_fp / (fd_fp + fd_tn)` | ratio | `[0, 1]` | Cum | Alive observers | Tick-sampled | `None` if `fp + tn == 0` |
| `fd_fdr` | `fd_fp / (fd_tp + fd_fp)` | ratio | `[0, 1]` | Cum | Alive observers | Tick-sampled | `None` if `tp + fp == 0` |
| `fd_fnr` | `fd_fn / (fd_tp + fd_fn)` | ratio | `[0, 1]` | Cum | Alive observers | Tick-sampled | `None` if `tp + fn == 0` |
| `fd_precision` | `fd_tp / (fd_tp + fd_fp)` | ratio | `[0, 1]` | Cum | Alive observers | Tick-sampled | `None` if `tp + fp == 0` |
| `fd_recall` | `fd_tp / (fd_tp + fd_fn)` | ratio | `[0, 1]` | Cum | Alive observers | Tick-sampled | `None` if `tp + fn == 0` |
| `false_failure_declaration_count` | Count of `SUSPICION_CHANGED` with `new == CONFIRMED_FAILED` while `not target.is_failed()` | events | `[0, ∞)` | Cum | Alive emitters; checked at emitter step time (same-tick battery-depletion caveat **M20**) | Counts each repeated transition | `0` |
| `detection_delay_mean` | `mean(max(0, conf_tick - failure_tick))` over `inc.observer_confirmed_at` | ticks | `[0, ∞)` | Event | `expected_observers` excludes robots already failed at `failure_tick` | 1st confirmation per `(incident, observer)` | `None` if no confirmations |
| `detection_delay_median` | `median(max(0, conf_tick - failure_tick))` | ticks | `[0, ∞)` | Event | Same | Same | `None` if no confirmations |
| `undetected_failure_observer_pairs` | `Σ len(inc.expected_observers - set(inc.observer_confirmed_at))` (**M16**) | pairs | `[0, ∞)` | Event | Exact set difference (out-of-set observers cannot mask misses) | Deduplicated by observer set | `0` |
| `unrecovered_observer_pairs` | `Σ len(rinc.affected_observers - set(rinc.observer_recovered_at))` (**M16**) | pairs | `[0, ∞)` | Event | Excludes isolated robots & partition-blocked pairs (**A2-D5**) | Deduplicated by observer set | `0` |
| `recovery_detection_time_mean` | `mean(max(0, rec_tick - recovery_tick))` over `rinc.observer_recovered_at` | ticks | `[0, ∞)` | Event | Alive reachable `affected_observers` only | 1st `RECOVERED`/`HEALTHY` per `(incident, observer)` | `None` if none recovered |
| `recovery_detection_time_median` | `median(max(0, rec_tick - recovery_tick))` | ticks | `[0, ∞)` | Event | Same | Same | `None` if none recovered |

---

## 4. Coordination, `O2` Split Yields & Recovery (24 keys)

| Metric key | Formula / Source | Unit | Interval | Inst/Cum | Failed-robot treatment | Duplicate treatment | Undefined |
|---|---|---|---|---|---|---|---|
| `duplicate_assignment_events` | New `(tid, ",".join(sorted(claimants)))` keys entering `_prev_dup_pairs` with `len > 1` (legacy) | events | `[0, ∞)` | Cum | Alive `active_task_id` only | Splits if claimant set changes (use `_episodes` for continuity) | `0` |
| `duplicate_assignment_episodes` | Transitions of `tid` from `<= 1` claimant to `> 1` claimants (**M14**) | episodes | `[0, ∞)` | Cum | Alive `active_task_id` only | 1 episode regardless of claimant-set churn | `0` |
| `duplicate_assignment_ticks` | Count of ticks where `dup_now > 0` | ticks | `[0, T]` | Cum | Alive `active_task_id` only | Binary per tick | `0` |
| `duplicate_completion_count` | `tm.duplicate_completion_count` (claims on already-`COMPLETED` task by different `robot_id`) | claims | `[0, ∞)` | Cum | Includes isolated alive robots | Counts every conflicting robot claim | `0` |
| `reassignment_count` | `trace.reassignment_events` (sole `active_task_id` claimant != `_prev_assigned_owners[tid]`) | events | `[0, ∞)` | Cum | Alive robots only; mixes necessary recovery & churn | Skipped on `len(claimants) > 1`; separate from unused `tm.reassignment_count` (**M13**) | `0` |
| `task_release_events` | Count of `TASK_RELEASED` emitted by peers | events | `[0, ∞)` | Cum | Alive observers | Per-observer (not deduplicated across peers) | `0` |
| `stale_yield_events` | Legacy sum of all `STALE_ASSIGNMENT_YIELDED` events (**M1** double-count fixed!) | events | `[0, ∞)` | Cum | Alive robots | Fixed single emit; **do not compare CBBA vs Greedy on this aggregate alone — use split keys below (`O2`)** | `0` |
| `stale_yield_reconcile_same_epoch` | Yields with `cause == "reconcile_same_epoch"` (**O2**) | events | `[0, ∞)` | Cum | Alive robots | Tie-break `(-progress, assigned_at, owner_id)` | `0` |
| `stale_yield_reconcile_same_epoch_active` | Subset of `reconcile_same_epoch` with `was_active == True` (**O2**) | events | `[0, ∞)` | Cum | Alive robots | Active-task yields only | `0` |
| `stale_yield_reconcile_higher_epoch` | Yields with `cause == "reconcile_higher_epoch"` (**O2**) | events | `[0, ∞)` | Cum | Alive robots | Epoch-advancing reconciliation takeovers | `0` |
| `stale_yield_reconcile_release` | Yields with `cause == "reconcile_release"` (`winning_owner is None`) (**O2**) | events | `[0, ∞)` | Cum | Alive robots | 1 per yield (M1 fixed) | `0` |
| `stale_yield_task_update_release` | Yields with `cause == "task_update_release"` (**O2**) | events | `[0, ∞)` | Cum | Alive robots | Active-task release only | `0` |
| `stale_yield_lease_renew_higher_epoch` | Yields with `cause == "lease_renew_higher_epoch"` (**O2**) | events | `[0, ∞)` | Cum | Alive robots | Valid higher-epoch `LEASE_RENEW` preemption | `0` |
| `stale_yield_allocator_higher_epoch` | Yields with `cause == "allocator_higher_epoch"` (**O2**) | events | `[0, ∞)` | Cum | Alive robots | CBBA/Greedy `handle_message()` higher-epoch loss of self ownership | `0` |
| `handoff_completed_events` | Count of `HANDOFF_COMPLETED` (ACK **or** `cbba_before_handoff_ack` detection) | events | `[0, ∞)` | Cum | Alive requester | Once per pending handoff | `0` |
| `lease_expired_events` | Total `LEASE_EXPIRED` emissions across observing peers (legacy) | events | `[0, ∞)` | Cum | Alive peers | Multiplied per observer | `0` |
| `unique_lease_expirations` | Deduplicated `LEASE_EXPIRED` keyed by `(task_id, old_epoch)` (**M12**) | expirations | `[0, ∞)` | Cum | Alive peers | Deduplicated across peers | `0` |
| `reconciliation_events` | Legacy count of `conflict_both_completed` + `record_completed` actions | events | `[0, ∞)` | Cum | Alive receivers | Excludes `adopt_remote`/`yield_stale` | `0` |
| `reconciliation_active_updates` | Count of `adopt_remote` + `yield_stale` reconciliation actions (**M11**) | events | `[0, ∞)` | Cum | Alive receivers | Separate from legacy `reconciliation_events` | `0` |
| `assignment_convergence_time` | First start tick of `convergence_stability_window` consecutive ticks with `cons ≥ 1 - 1e-9`, `dup_now == 0`, and `≥ 1` assigned active task (**M10**) | 0-idx tick | `[0, T-1]` | Event | Alive robots | Blocks vacuous all-`None` / empty-task convergence | `None` if never met |
| `post_heal_convergence_delay` | `post_heal_convergence_tick - last_perturbation_heal_tick` | ticks | `[0, T-1]` | Event | Alive robots | Overwritten on each heal | `None` if no heal or not converged |
| `assignment_consistency_mean` | `consistency_sum / consistency_samples` (samples where `active_tids` non-empty and `>= 2` alive) (**M10**) | ratio | `[0, 1]` | Mean of inst | Alive robots | Excludes empty post-completion ticks; note `None == None` still counts as agreement | `None` if 0 samples |
| `assignment_consistency_final` | `_compute_assignment_consistency(failed_after)` at end (**M10**) | ratio | `[0, 1]` | Inst | Alive robots | Returns `None` if `active_tids` empty | `None` if `< 2` alive or no active tasks |
| `post_reconnection_recovery_rate` | `min(1.0, repaired_after_heal_completed / |pending_tasks_at_last_heal|)` (**M4**) | ratio | `[0, 1]` | Cum | All pending tasks at last heal; counter reset on each heal | Resets on every `_mark_heal_checkpoint()` | `None` if no heal or 0 pending |

**Disjoint `O2` sum identity:**
`stale_yield_events == stale_yield_reconcile_same_epoch + stale_yield_reconcile_higher_epoch + stale_yield_reconcile_release + stale_yield_task_update_release + stale_yield_lease_renew_higher_epoch + stale_yield_allocator_higher_epoch`.
*(Normal same-epoch CBBA Table I and Greedy auction contention yields are deliberately excluded from `stale_yield_events` so normal coordination is not conflated with fault-recovery stale yields.)*

---

## 5. Communication Accounting (`O3`, 34 keys)

### Exact Conservation Identities (verified on every run in `test_o3_network_conservation_identities_exact`)

1. **Logical radio layer (post failed-sender and self-unicast filtering, pre-fanout):**
   `radio_tx_count == radio_tx_allowed + radio_tx_bw_dropped`
   `radio_tx_bytes == radio_tx_allowed_bytes + radio_tx_bw_dropped_bytes`
2. **Send-side hop layer:**
   `total_messages == messages_lost_bandwidth + unreachable_at_send + messages_lost_channel + enqueued_pair_hops`
   where `unreachable_at_send == messages_lost_sender_failed + messages_lost_receiver_failed_at_send + messages_lost_partition_at_send + messages_lost_range`.
3. **Arrival-side hop layer:**
   `enqueued_pair_hops == messages_delivered + messages_lost_ttl + messages_lost_receiver_failed_at_delivery + messages_lost_partition_at_delivery + messages_in_flight_at_end`.
4. **End-to-end hop conservation:**
   `total_messages == messages_delivered + messages_lost_total + messages_in_flight_at_end`.

### Complete Communication Key List

| Metric key | Formula / Definition | Unit | Undefined |
|---|---|---|---|
| `total_messages` | `net.total_sent` (`attempted_pair_hops`, post failed-sender/self-unicast filter) | hops | `0` |
| `messages_delivered` | `net.total_delivered` (deposited into receiver inbox; note `drop_inboxes_for` caveat **M18**) | hops | `0` |
| `messages_lost_total` | Sum of 7 `lost_*` counters | hops | `0` |
| `messages_lost_channel` | Bernoulli / GE / distance / zone-attenuation drops | hops | `0` |
| `messages_lost_partition` | `at_send + at_delivery` partition/isolation drops | hops | `0` |
| `messages_lost_partition_at_send` | Dropped in `send_batch()` due to partition/isolation | hops | `0` |
| `messages_lost_partition_at_delivery` | Dropped in `deliver_due()` due to partition/isolation | hops | `0` |
| `messages_lost_bandwidth` | Fanout target count of `bw_dropped` logical frames | hops | `0` |
| `messages_lost_range` | Dropped in `send_batch()` due to topology/LOS/attenuation (not re-checked in `deliver_due`) | hops | `0` |
| `messages_lost_ttl` | Dropped in `deliver_due()` because `current_tick - send_time > ttl` | hops | `0` |
| `messages_lost_sender_failed` | Legacy field (`0` in `send_batch()` since dead senders cannot transmit on radio after **A2-D9** fix) | hops | `0` |
| `messages_lost_receiver_failed` | `at_send + at_delivery` failed-receiver drops | hops | `0` |
| `messages_lost_receiver_failed_at_send` | Dropped in `send_batch()` because target failed | hops | `0` |
| `messages_lost_receiver_failed_at_delivery` | Dropped in `deliver_due()` because target failed | hops | `0` |
| `radio_tx_count` | Logical outbound frames emitted by alive senders (excl. self-unicast) | frames | `0` |
| `radio_tx_allowed` | Logical outbound frames passing `BandwidthLimiter` | frames | `0` |
| `radio_tx_bw_dropped` | Logical outbound frames rejected by `BandwidthLimiter` | frames | `0` |
| `radio_tx_bytes` | Total bytes of logical outbound frames | bytes | `0` |
| `radio_tx_allowed_bytes` | Bytes of allowed logical outbound frames | bytes | `0` |
| `radio_tx_bw_dropped_bytes` | Bytes of bandwidth-dropped logical outbound frames | bytes | `0` |
| `enqueued_pair_hops` | Pair hops admitted to `MessageQueue` | hops | `0` |
| `messages_in_flight_at_end` | `queue.in_flight_count` remaining at horizon | hops | `0` |
| `bytes_in_flight_at_end` | `queue.bytes_in_flight` remaining at horizon | bytes | `0` |
| `unreachable_at_send` | `lost_sender_failed + lost_receiver_failed_at_send + lost_partition_at_send + lost_range` | hops | `0` |
| `unreachable_attempts` | `unreachable_at_send + lost_receiver_failed_at_delivery + lost_partition_at_delivery` | hops | `0` |
| `delivery_ratio` | Legacy `total_delivered / total_sent` (**penalized by partitions, dead targets & in-flight!**) | ratio | `None` if `total_sent == 0` |
| `reachable_delivery_ratio` | `total_delivered / max(0, total_sent - unreachable_attempts - in_flight)` | ratio | `None` if denominator `0` |
| `channel_delivery_ratio` | `total_delivered / (total_delivered + lost_channel + lost_ttl)` | ratio | `None` if denominator `0` |
| `comm_overhead_msgs_per_task` | `total_sent / total_tasks` (legacy fanout hops) | hops/task | `None` if `num_tasks == 0` |
| `comm_overhead_bytes_per_task` | `bytes_sent / total_tasks` (legacy fanout bytes) | bytes/task | `None` if `num_tasks == 0` |
| `comm_overhead_radio_msgs_per_task` | `radio_tx_count / total_tasks` | frames/task | `None` if `num_tasks == 0` |
| `comm_overhead_radio_bytes_per_task` | `radio_tx_bytes / total_tasks` | bytes/task | `None` if `num_tasks == 0` |
| `comm_overhead_delivered_bytes_per_task` | `bytes_delivered / total_tasks` | bytes/task | `None` if `num_tasks == 0` |
| `avg_delivery_latency` | `mean(net.latencies)` (`delivery_time - send_time`) | ticks | `None` if 0 delivered |
| `p95_delivery_latency` | `np.percentile(net.latencies, 95)` | ticks | `None` if 0 delivered |
| `out_of_order_deliveries` | Delivered hops with `seq_num < prev_seq` AND `(send_time != prev_send or deliv_tick > prev_deliv)` (**M18** fixes same-tick priority BW false positives) | hops | `0` |

*(Count: 36 communication keys total.)*

---

## 6. Resource & Robustness Helpers (4 keys)

| Metric key | Formula / Definition | Unit | Undefined |
|---|---|---|---|
| `wall_time_seconds` | Caller-supplied elapsed wall time | s | `None` |
| `peak_rss_mb` | Process high-water RSS (`resource.RUSAGE_SELF.ru_maxrss / 1024`) — **note: process-lifetime HWM, not per-trial peak** | MiB | `None` |
| `mission_degradation` | `baseline_tcr - impaired_tcr` matched on all present design cols (`algorithm`, `detector`, `reallocation_policy`, `bernoulli_loss`, `num_robots`, `num_tasks`, `seed`) (**M7**) | ratio diff | `None` |
| `completion_ratio_vs_baseline` | `impaired_tcr / baseline_tcr` (**M7**) | ratio | `None` if `baseline_tcr <= 0` or missing |

---

## 7. Statistical & Reporting Conventions

- `holm_bonferroni()` (**M9**): filters non-finite entries before sorting and returns `math.nan` in their original positions rather than corrupting finite adjusted p-values.
- `cohens_dz_paired()` / `hedges_g()` (**M17**): return `None` when variance is zero with non-zero mean (never `±inf`); `compare_paired()` raises `ValueError` on mismatched lengths.
- `compare_independent()` (**M17**): returns `shapiro_p_* = None` (not `0.0`) on constant groups and skips `scipy.stats.levene` (`levene_p = None`) when both groups are constant (eliminating `RuntimeWarning`).
- `generate_report()` (**M8**, **M17**, **M19**): stratifies pairwise comparisons by all non-`compare_col`, non-`seed` design columns (`algorithm`, `detector`, `reallocation_policy`, `bernoulli_loss`, `num_robots`, `num_tasks`), guards `"scenario" in df.columns`, sanitizes non-finite floats to `null`, and writes strict RFC 8259 JSON (`allow_nan=False`).

