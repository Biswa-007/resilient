# RESILIENT — Phase 3 Experiment Plan

Reproducible 20-seed experimental plan investigating **Decentralized Multi-Agent Coordination Under Unreliable Communication** using Phase 2–corrected metrics (`O2`, `O3`, `M1`–`M19`) and a clean, licensed Git provenance baseline (`Biswa-007/resilient`, MIT `LICENSE`, commit `f31e716`).

> **Status:** Core suites **P3-A (`240`), P3-B (`360`), P3-C (`240`), and P3-D (`240`) — 1,080 trials** plus non-clique liveness follow-up **P3-G (`540`) & P3-G-CAP (`80`) — 620 trials** (`1,700` total Phase 3 trials, `seeds 0–19`) are **COMPLETE & VERIFIED**. **P3-E has NOT been executed yet.** Next planned milestone: **P3-F** (Section 10 — planning only, not started).
> **Preservation rule:** All historical outputs under `experiments/results/val_20seed_*`, `experiments/results/detector_suite/`, `experiments/results/validation_suite/`, and `experiments/analysis/*` remain **read-only and untouched**. All Phase 3 outputs go strictly to `experiments/results/phase3_20seed_*` and `experiments/analysis/phase3_20seed_*`.
> **Scientific discipline:** No algorithm behavior is modified, and no novelty, optimality, or universal CBBA convergence claim is made without empirical evidence (`A1-D1`).

---

## 1. Existing Experiment Infrastructure Audit

Inspected modules/scripts (without re-analyzing unchanged simulation core):
- [scenarios.py](file:///home/biswa/Projects/Resilient/src/resilient/experiments/scenarios.py): Supports Scenarios A–H (`baseline`, `random_packet_loss`, `bursty_packet_loss`, `temporary_disconnection`, `permanent_failure`, `network_partition`, `reconnection`, `scaling`).
- [seeds.py](file:///home/biswa/Projects/Resilient/src/resilient/experiments/seeds.py): `SeedManager.seed_range(0, 20)` produces deterministic matched seeds `0..19`.
- [batch_runner.py](file:///home/biswa/Projects/Resilient/src/resilient/experiments/batch_runner.py): Sequential execution (`gc.collect()` per trial), incremental CSV streaming, `sim_config_hash()` `--resume` deduplication, and `manifest.json` merge history.
- [runner.py](file:///home/biswa/Projects/Resilient/src/resilient/experiments/runner.py): Persists `git_commit`, `config_hash`, `sim_config_hash`, `seed`, `resilient_version`, `python_version`, and `platform`.
- [run_experiment.py](file:///home/biswa/Projects/Resilient/scripts/run_experiment.py): Supports `--scenarios`, `--algorithms`, `--detectors`, `--policies`, `--topologies`, `--comm-range`, `--cost-min/max`, `--deadline-fraction/min/max`, `--loss-sweep`, `--seeds`, `--seed-start`, `--robots`, `--tasks`, `--ticks`, `--output-dir`, `--save-artifacts`, `--save-events`, `--resume` (verified by `tests/unit/test_run_experiment_cli.py`, 4/4 passed; default behavior preserved).
- [analyze_results.py](file:///home/biswa/Projects/Resilient/scripts/analyze_results.py): Calls Phase 2–stratified `generate_report()` (writes RFC-8259 `summary.json`, `report.md`, and static comparison chart).

### Historical Outputs Preserved (Dec 30, pre-Phase-2)
| Directory | Trials | Measured Duration | Fixed Setup |
|---|---:|---:|---|
| `experiments/results/val_20seed_alg/` | 240 | `2m 41s` | `8r/28t/260t`, `cbba/greedy`, `6` scenarios, `fixed`, `wait_until_confirmed` |
| `experiments/results/val_20seed_det/` | 360 | `6m 32s` | `8r/28t/260t`, `cbba`, `6` detectors, `3` scenarios |
| `experiments/results/val_20seed_policy/` | 160 | `2m 40s` | `8r/28t/260t`, `cbba`, `4` policies, `2` scenarios |

---

## 2. Pilot Findings (9 Single-Seed Trials, Post-Phase-2)

Ran `seed=0`, `8r/28t/260t`, `comm_range=45.0`, `cost_min=12.0`, `cost_max=26.0`, `deadline_fraction=0.6`, `deadline_min=90`, `deadline_max=240` (18s total, **no** large batch started):

| Scenario | Alg | Detector | Policy | Topo | Loss | Wall Time | `tcr` | `mct` | `fp` | `dr` | `rdr` | `work_eff` | `radio_tx` | `sy (se, he, ahe)` |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `baseline` | `cbba` | `fixed` | `wait_until_confirmed` | `full` | 0.00 | `2.008s` | 0.964 | 140 | 0 | 1.000 | 1.000 | 0.998 | 1998 | `13 (13, 0, 0)` |
| `baseline` | `greedy` | `fixed` | `wait_until_confirmed` | `full` | 0.00 | `0.808s` | 1.000 | 123 | 0 | 1.000 | 1.000 | 1.000 | 1521 | `0 (0, 0, 0)` |
| `random_packet_loss` | `cbba` | `fixed` | `wait_until_confirmed` | `full` | 0.35 | `1.489s` | 1.000 | 132 | 0 | 0.655 | 0.656 | 0.979 | 1830 | `13 (13, 0, 0)` |
| `random_packet_loss` | `cbba` | `fixed` | `wait_until_confirmed` | `full` | 0.50 | `1.373s` | 1.000 | 160 | 0 | 0.506 | 0.506 | 0.990 | 1782 | `29 (29, 0, 0)` |
| `bursty_packet_loss` | `cbba` | `consensus` | `wait_until_confirmed` | `full` | 0.00 | `1.786s` | 1.000 | 147 | 0 | 0.673 | 0.673 | 1.000 | 2590 | `33 (33, 0, 0)` |
| `reconnection` | `cbba` | `classifier` | `lease_expiry` | `full` | 0.00 | `1.951s` | 1.000 | 171 | 32 | 0.733 | 1.000 | 0.784 | 2273 | `16 (13, 1, 1)` |
| `reconnection` | `cbba` | `fixed` | `wait_until_confirmed` | `range` | 0.00 | `1.740s` | 0.929 | 185 | 54 | 0.481 | 1.000 | 0.719 | 2623 | `319 (58, 18, 214)` |
| `permanent_failure` | `cbba` | `fixed` | `wait_until_confirmed` | `full` | 0.00 | `2.215s` | 0.964 | 145 | 0 | 0.928 | 1.000 | 0.998 | 1781 | `12 (12, 0, 0)` |
| `temporary_disconnection` | `cbba` | `immediate` | `immediate_on_suspect` | `full` | 0.00 | `1.953s` | 1.000 | 133 | 14 | 0.925 | 1.000 | 0.897 | 1999 | `9 (9, 0, 0)` |

**Key pilot takeaways directly motivating the Phase 3 design:**
1. **`O3` separates channel loss from partitions/range:** Under `reconnection`, legacy `delivery_ratio` dropped to `0.733` (`full`) and `0.481` (`range`), while `reachable_delivery_ratio` remained **`1.000`**.
2. **`O2` prevents CBBA vs Greedy bias:** Even after removing the tick-1 `RECONCILE_SYNC` storm, periodic `RECONCILE_SYNC` (`interval=25`) still generates `se=13` same-epoch tie-break yields in lossless `cbba:baseline` (`greedy:baseline` has `0`). Always analyze `stale_yield_reconcile_higher_epoch`, `stale_yield_allocator_higher_epoch`, and `stale_yield_task_update_release` separately from `stale_yield_reconcile_same_epoch`.
3. **`work_efficiency` exposes hidden split-brain cost:** `tcr` stays near `0.93–1.00` (ceiling effect), yet `work_efficiency` falls to `0.719` (`28.1%` wasted work) on `reconnection/range` and `0.784` (`21.6%` wasted work) on `reconnection/classifier/lease_expiry`. Phase 3 must evaluate continuous cost/efficiency/reliability metrics alongside `task_completion_rate`.

---

## 3. Phase 3 Experiment Matrix (`seeds = 0..19`, `n = 20`)

Common baseline: `num_robots=8`, `num_tasks=28`, `duration_ticks=260`, `cost_min=12.0`, `cost_max=26.0`, `deadline_fraction=0.6`, `deadline_min=90`, `deadline_max=240`, `comm_range=45.0` (when `topology="range"`), `record_events=False` (unless `--save-events` requested for trace case studies).

| Suite | Focus | Varied Factors | Fixed Factors | Trials | Est. Runtime (measured rate) | Output Dir |
|---|---|---|---|---:|---:|---|
| **P3-A** (`alg`) | Coordination under unreliable comm | `2` algs (`cbba`, `greedy`) × `6` scenarios (`baseline`, `random_packet_loss p=0.35`, `bursty_packet_loss`, `temporary_disconnection`, `permanent_failure`, `reconnection`) | `full`, `fixed`, `wait_until_confirmed` | **240** | **5–6 min** (`120×1.8s + 120×0.8s`) | `experiments/results/phase3_20seed_alg/` |
| **P3-B** (`det`) | Failure detection trade-offs | `6` detectors (`immediate`, `fixed`, `adaptive_ewma`, `phi_accrual`, `consensus`, `classifier`) × `3` scenarios (`bursty_packet_loss`, `temporary_disconnection`, `permanent_failure`) | `cbba`, `full`, `wait_until_confirmed` | **360** | **10–13 min** (`360×1.7–2.2s`) | `experiments/results/phase3_20seed_det/` |
| **P3-C** (`policy`) | Recovery & reallocation policy | `4` policies (`immediate_on_suspect`, `wait_until_confirmed`, `lease_expiry`, `conservative_hold`) × `3` scenarios (`temporary_disconnection`, `permanent_failure`, `reconnection`) | `cbba`, `full`, `fixed` | **240** | **7–8 min** (`240×1.8–2.0s`) | `experiments/results/phase3_20seed_policy/` |
| **P3-D** (`topo`) | Topology × partition coupling (`O3`) | `3` topologies (`full`, `range`, `k_nearest`) × `2` algs (`cbba`, `greedy`) × `2` scenarios (`baseline`, `reconnection`) | `fixed`, `wait_until_confirmed` | **240** | **5–6 min** (`120×1.8s + 120×0.8s`) | `experiments/results/phase3_20seed_topo/` |
| **P3-E** (`loss_sweep`, optional) | Loss-rate dose response | `6` Bernoulli loss levels (`0.0, 0.1, 0.2, 0.35, 0.5, 0.7`) × `2` algs (`cbba`, `greedy`) | `full`, `fixed`, `wait_until_confirmed` | **240** | **5–6 min** | `experiments/results/phase3_20seed_loss_sweep/` |

- **Core (P3-A + P3-B + P3-C + P3-D):** **1,080 trials ≈ 27–33 min** sequential CPU (`< 300 MB` RSS).
- **Full (+ P3-E):** **1,320 trials ≈ 32–39 min**.
- **Optional follow-up (not in core batch):** Targeted accepted-handoff scenario under heterogeneous battery + packet loss (`V4` Suite B gap), and `O1` tail-retention ablation if approved.

---

## 4. Primary Metrics & Statistical Analysis Plan

Every suite reports matched-seed (`0..19`) **paired comparisons** (`compare_paired()` with Shapiro-Wilk normality check → `paired_t` / Cohen's `d_z` or `wilcoxon_signed_rank` / rank-biserial) stratified across all non-compared design columns, plus **Holm-Bonferroni** adjusted p-values and 95% bootstrap CIs (`seed=12345`):

- **Mission & efficiency:** `task_completion_rate`, `mission_completion_time`, `tasks_expired`, `work_efficiency`, `wasted_work_units`, `workload_jain_fairness_alive`.
- **Detection & recovery:** `fd_fpr`, `fd_fdr`, `fd_fnr`, `false_failure_declaration_count`, `detection_delay_mean`, `undetected_failure_observer_pairs`, `recovery_detection_time_mean`, `unrecovered_observer_pairs`, `post_reconnection_recovery_rate`.
- **Coordination (`O2` split):** `reassignment_count`, `duplicate_assignment_episodes`, `duplicate_assignment_ticks`, `duplicate_completion_count`, `unique_lease_expirations`, `assignment_consistency_mean`, `assignment_convergence_time`, `post_heal_convergence_delay`, `stale_yield_reconcile_same_epoch`, `stale_yield_reconcile_higher_epoch`, `stale_yield_reconcile_release`, `stale_yield_task_update_release`, `stale_yield_lease_renew_higher_epoch`, `stale_yield_allocator_higher_epoch`, `reconciliation_active_updates`.
- **Communication (`O3`):** `radio_tx_count`, `radio_tx_bytes`, `comm_overhead_radio_msgs_per_task`, `comm_overhead_radio_bytes_per_task`, `delivery_ratio` (legacy), `reachable_delivery_ratio`, `channel_delivery_ratio`, `avg_delivery_latency`, `p95_delivery_latency`, `messages_in_flight_at_end`, `out_of_order_deliveries`.

---

## 5. Planned Commands (Do Not Execute Until Approved)

### Option 1 — Using existing `scripts/run_experiment.py` (default task/deadline settings, no CLI edit needed)
```bash
source .venv/bin/activate

# P3-A (default task/cost settings — note: easier deadlines may cause TCR ceiling)
python scripts/run_experiment.py \
  --scenarios baseline random_packet_loss bursty_packet_loss temporary_disconnection permanent_failure reconnection \
  --algorithms cbba greedy --detectors fixed --loss-sweep 0.35 \
  --seeds 20 --seed-start 0 --robots 8 --tasks 28 --ticks 260 \
  --output-dir experiments/results/phase3_20seed_alg

# P3-B (6 detectors × 3 scenarios)
python scripts/run_experiment.py \
  --scenarios bursty_packet_loss temporary_disconnection permanent_failure \
  --algorithms cbba --detectors immediate fixed adaptive_ewma phi_accrual consensus classifier \
  --seeds 20 --seed-start 0 --robots 8 --tasks 28 --ticks 260 \
  --output-dir experiments/results/phase3_20seed_det

# P3-E (loss sweep 0.0..0.7)
python scripts/run_experiment.py \
  --scenarios random_packet_loss --algorithms cbba greedy --detectors fixed \
  --loss-sweep 0.0 0.1 0.2 0.35 0.5 0.7 \
  --seeds 20 --seed-start 0 --robots 8 --tasks 28 --ticks 260 \
  --output-dir experiments/results/phase3_20seed_loss_sweep
```

### Option 2 — Recommended (after adding `--policies`, `--topologies`, `--comm-range`, `--cost-min/max`, `--deadline-fraction/min/max` to `scripts/run_experiment.py`)
Supports **all five suites (P3-A through P3-E)** with identical hardened deadlines/cost (`cost 12..26`, `deadline_fraction=0.6`, `90..240`) matching the prior `val_20seed_*` difficulty and our pilot above, followed by analysis:

```bash
python scripts/analyze_results.py \
  --results experiments/results/phase3_20seed_alg/results.csv \
  --output-dir experiments/analysis/phase3_20seed_alg \
  --compare-col algorithm --metric work_efficiency

python scripts/analyze_results.py \
  --results experiments/results/phase3_20seed_det/results.csv \
  --output-dir experiments/analysis/phase3_20seed_det \
  --compare-col detector --metric false_failure_declaration_count

python scripts/analyze_results.py \
  --results experiments/results/phase3_20seed_policy/results.csv \
  --output-dir experiments/analysis/phase3_20seed_policy \
  --compare-col reallocation_policy --metric work_efficiency
```

*(Also run `--metric task_completion_rate` and `--metric mission_completion_time` per suite; `analyze_results.py` outputs stratified `report.md`, `summary.json`, and comparison PNG.)*

---

## 7. Completed Results — P3-A (`experiments/results/phase3_20seed_alg/`, 2026-12-31)

- **Execution:** `240` trials (`seeds 0–19`, `8r/28t/260t`, `full`, `fixed`, `wait_until_confirmed`, `cost 12..26`, `deadline_fraction=0.6`, `90..240`, `p=0.35`, `--save-artifacts`). Wall time: **`2m 31s`** (`139.97s` summed simulation time; `472.53 MB` max process HWM RSS).
- **Integrity checks (all passed):** `240` CSV rows (`106` cols), `240` unique `sim_config_hash` & `config_hash`, `240` trial artifact dirs all recording `git_commit: "f31e716"`, `O2` disjoint sum exact (`240/240`), all 4 `O3` conservation identities exact (`240/240`), strict RFC-8259 JSON in all 7 analysis `summary.json` files, historical `val_20seed_*` untouched.
- **Analysis artifacts:** `experiments/analysis/phase3_20seed_alg/{task_completion_rate,mission_completion_time,work_efficiency,comm_overhead_radio_bytes_per_task,reassignment_count,duplicate_assignment_episodes,reachable_delivery_ratio}/`.

### Aggregated Means (`n = 20` per cell)

| Scenario | Alg | `tcr` | `mct` | `work_eff` | `wasted_work` | `reassign` | `dup_ep` | `dup_comp` | `sy_se` | `sy_he` | `sy_ahe` | `dr` | `rdr` | `radio_B/task` | `ff_decl` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `baseline` | `cbba` | 0.991 | 139.95 | 0.977 | 12.51 | 9.50 | 10.35 | 0.10 | 17.55 | 0.00 | 0.00 | 0.999 | 1.000 | 65,793 | 0.00 |
| `baseline` | `greedy` | 0.954 | 130.95 | 1.000 | 0.05 | 0.40 | 3.40 | 0.00 | 0.15 | 0.00 | 0.00 | 1.000 | 1.000 | 32,288 | 0.00 |
| `bursty_packet_loss` | `cbba` | 0.989 | 152.65 | 0.968 | 17.35 | 9.25 | 11.40 | 0.15 | 24.30 | 0.00 | 0.00 | 0.685 | 0.686 | 59,228 | 1.30 |
| `bursty_packet_loss` | `greedy` | 0.957 | 130.70 | 0.999 | 0.45 | 0.95 | 4.95 | 0.00 | 1.10 | 0.00 | 0.00 | 0.678 | 0.678 | 26,732 | 3.75 |
| `permanent_failure` | `cbba` | 0.986 | 158.10 | 0.975 | 13.71 | 10.55 | 10.75 | 0.10 | 17.45 | 0.00 | 0.00 | 0.924 | 1.000 | 57,993 | 0.00 |
| `permanent_failure` | `greedy` | 0.939 | 145.70 | 0.994 | 3.25 | 1.00 | 3.95 | 0.00 | 0.15 | 0.00 | 0.00 | 0.925 | 1.000 | 26,210 | 0.00 |
| `random_packet_loss` | `cbba` | 0.989 | 151.60 | 0.966 | 18.92 | 9.65 | 11.05 | 0.45 | 23.85 | 0.00 | 0.00 | 0.649 | 0.650 | 55,968 | 0.00 |
| `random_packet_loss` | `greedy` | 0.952 | 131.25 | 0.998 | 0.85 | 0.85 | 4.95 | 0.00 | 0.50 | 0.00 | 0.00 | 0.650 | 0.650 | 23,602 | 0.00 |
| `reconnection` | `cbba` | 0.986 | 174.40 | 0.805 | 128.38 | 9.55 | 14.40 | 4.90 | 22.45 | 1.15 | 0.90 | 0.780 | 1.000 | 63,007 | 32.00 |
| `reconnection` | `greedy` | 0.946 | 149.00 | 0.782 | 141.18 | 0.40 | 8.55 | 5.10 | 0.40 | 0.00 | 0.00 | 0.716 | 1.000 | 29,814 | 32.00 |
| `temporary_disconnection` | `cbba` | 0.988 | 149.40 | 0.912 | 50.75 | 9.25 | 11.55 | 1.90 | 18.25 | 0.15 | 0.15 | 0.930 | 1.000 | 65,742 | 14.00 |
| `temporary_disconnection` | `greedy` | 0.957 | 133.10 | 0.933 | 37.08 | 0.30 | 4.55 | 1.55 | 0.15 | 0.00 | 0.00 | 0.896 | 1.000 | 32,377 | 14.00 |

### Key Paired Comparisons (`CBBA - GREEDY`, Holm-adjusted, `n = 20`)
- **`task_completion_rate`:** CBBA higher in all 6 scenarios (`+0.0304` to `+0.0464`, `p_holm ≤ 0.026`).
- **`mission_completion_time`:** Greedy faster in all 6 scenarios (`CBBA - Greedy = +9.0` to `+25.4` ticks, `p_holm ≤ 0.011`).
- **`work_efficiency`:** Greedy higher in 5/6 scenarios (`-0.0191` to `-0.0324`, `p_holm ≤ 0.030`); under `reconnection`, CBBA was `+0.0229` (`p_holm = 0.082`, **not significant**).
- **`comm_overhead_radio_bytes_per_task`:** CBBA used `~2.0×–2.4×` more radio bytes/task (`+31,783` to `+33,505 B/task`, `p_holm ≤ 1.0e-22`).
- **`reassignment_count` & `duplicate_assignment_episodes`:** CBBA higher in all 6 scenarios (`+8.30` to `+9.55` reassignments, `p_holm ≤ 8.3e-5`; `+5.85` to `+7.00` dup episodes, `p_holm ≤ 1.7e-4`).
- **`reachable_delivery_ratio`:** Identically `1.000` for both on `permanent_failure`, `reconnection`, and `temporary_disconnection` (confirming `O3` removes the legacy `delivery_ratio` partition artifact where Greedy appeared worse at `0.716 vs 0.780`).
- **Actual total runtime (P3-A..D):** `15m 02s` (`902s` total: P3-A `151s`, P3-B `365s`, P3-C `222s`, P3-D `164s`).
- **Important caveat:** No claim of overall algorithmic superiority is made — P3-A documents a clear **TCR vs makespan / radio overhead / churn trade-off** under the current uncapped CBBA (`A1-D1`) and `O1` tail-reset defaults.

---

## 8. Completed Results — P3-B, P3-C & P3-D (`840` trials, `seeds 0–19`, 2026-12-31)

- **Execution & integrity (all passed):** `git_commit: "f31e716"` on all `840/840` trial `metadata.json` files; unique `sim_config_hash` & `config_hash` (`360/360`, `240/240`, `240/240`); `O2` disjoint sum exact (`840/840`); all 4 `O3` conservation identities exact (`840/840`); historical `val_20seed_*` and `P3-A` untouched.
  - **P3-B (`experiments/results/phase3_20seed_det/`):** `360` trials, `365s` wall (`348.34s` sim), `192.55 MB` max HWM RSS.
  - **P3-C (`experiments/results/phase3_20seed_policy/`):** `240` trials, `222s` wall (`210.73s` sim), `190.45 MB` max HWM RSS.
  - **P3-D (`experiments/results/phase3_20seed_topo/`):** `240` trials, `164s` wall (`152.87s` sim), `190.59 MB` max HWM RSS. Analysis copy enriched with `topology` from saved `config.yaml` at `experiments/analysis/phase3_20seed_topo/results_with_topology.csv` (`full=80, range=80, k_nearest=80`).

### P3-B Key Results (Failure Detectors, `cbba`, `full`, `n = 20`)
- **`bursty_packet_loss`:** `consensus` (`0.00` false decl, `fd_fpr=0.000`, `work_eff=0.9822`) and `classifier` (`0.00`, `fd_fpr=0.000`, `work_eff=0.9793`) eliminated false failures; `fixed` had `1.30` (`work_eff=0.9683`). By contrast, `phi_accrual` (`61.10`, `work_eff=0.9416`, `ahe=55.70`), `adaptive_ewma` (`83.40`, `work_eff=0.9375`, `ahe=68.90`), and `immediate` (`221.65`, `fd_fpr=0.1430`, `work_eff=0.8623`, `wasted=82.63`, `ahe=162.60`) triggered heavy false-failure cascades (`22/45` pairs `p_holm < 0.05` on `false_failure_declaration_count`; `fixed - immediate = +0.0339` on `tcr`, `p_holm = 0.0111`).
- **`permanent_failure`:** All 6 detectors had `0.00` false decl and `0.0` undetected observer pairs. Detection delay: `immediate`/`phi_accrual` **`6.0` ticks** (`fnr=0.0308`), `adaptive_ewma` **`8.0` ticks** (`fnr=0.0410`), `consensus`/`classifier` **`26.0` ticks** (`fnr=0.1333`), `fixed` **`56.0` ticks** (`fnr=0.2872`).
- **`temporary_disconnection`:** `consensus` and `classifier` halved false declarations (`7.00` vs `14.00` for all other detectors; `recovery_detection_time_mean=1.0` for all).

### P3-C Key Results (Reallocation Policies, `cbba`, `fixed`, `full`, `n = 20`)
- **`0/18` Holm-significant differences** on either `work_efficiency` or `task_completion_rate` across all 4 policies.
- Mild non-significant trend on `reconnection`: `immediate_on_suspect` had higher `wasted_work` (`149.14` vs `128.38`), `tasks_expired` (`0.75` vs `0.40`), `task_release_events` (`65.00` vs `48.00`), and `duplicate_completion_count` (`5.80` vs `4.90`); `lease_expiry` generated `12.95` `unique_lease_expirations` (vs `0.00` for others). `conservative_hold` and `wait_until_confirmed` were nearly indistinguishable under `fixed` + `full`.

### P3-D Key Results (Topology × Algorithm, `fixed`, `wait_until_confirmed`, `n = 20`)
- **`O3` exactness:** `reachable_delivery_ratio` remained identically **`1.000`** across all `240/240` trials while legacy `delivery_ratio` dropped by **`-0.29` to `-0.43`** on `range`/`k_nearest` (`p_holm ≤ 9.5e-6`).
- **Sparse-topology degradation:** `work_efficiency` dropped significantly vs `full` for both algorithms (`CBBA baseline: -0.046 range / -0.052 k_nearest`, `p_holm ≤ 0.016`; `Greedy baseline: -0.021 / -0.022`, `p_holm ≤ 0.003`).
- **Opposite radio-overhead trends:** On `baseline`, `CBBA` `radio_bytes/task` **rose** (`+6,327 B` `range`, `+5,596 B` `k_nearest`, `p_holm ≤ 1.3e-4`), while `Greedy` **fell** (`-6,109 B` `range`, `-8,296 B` `k_nearest`, `p_holm ≤ 9.8e-8`).
- **Epoch-bump storm (`O2`):** On lossless fault-free `baseline`, `CBBA` `stale_yield_allocator_higher_epoch` jumped from **`0.00` (`full`) → `107.55` (`range`) / `108.90` (`k_nearest`)** (`p_holm ≤ 1.36e-12`, `d_z = 4.2`), and on `reconnection` from `0.90 → 83.50 / 120.65`. `false_failure_declaration_count` rose from `0.0 → 39.6` (`CBBA`) and `37.2–38.6` (`Greedy`) solely from non-neighbor peers lacking direct heartbeats.

### Verified Anomalies (Input to Next Experiment)
1. **Schema gap:** `compute_run_metrics()` omits a `topology` column from `results.csv` (had to join from saved `config.yaml`).
2. **Non-clique epoch storm:** Without multi-hop heartbeat gossip or neighbor-scoped failure authority, non-neighbor robots in `range`/`k_nearest` falsely declare each other failed (`37–40` false decl on fault-free `baseline`), triggering `108+` CBBA higher-epoch yields and inflating radio traffic.
3. **Detector equivalence in zero-loss scenarios:** `classifier` ≈ `consensus` on `permanent_failure` and `temporary_disconnection`, and `immediate` ≈ `phi_accrual` on the same two scenarios (differing mainly under `bursty_packet_loss`).
4. **Weak policy separation under `fixed` + `full`:** `conservative_hold` vs `wait_until_confirmed` barely diverge when the detector is already conservative (`15/30/60`).
5. **Recommended next research experiment:** Run a **P3-F: Detector × Policy × Topology Interaction** study (`{immediate, adaptive_ewma, consensus, classifier}` × `{immediate_on_suspect, lease_expiry, wait_until_confirmed}` × `{full, range}` on `bursty_packet_loss` & `temporary_disconnection`), preceded by (a) adding `topology` to `compute_run_metrics()` and (b) optionally running **P3-E** Bernoulli loss sweep (`~2–3 min`) or investigating **neighbor-scoped / multi-hop heartbeat evidence** to eliminate false failures on non-clique graphs.

---

## 6. Known Methodological Caveats (Carry Into Phase 3 Report)

1. **`A1-D1`:** Uncapped CBBA does not guarantee DMG or convergence; interpret CBBA results empirically alongside consistency/convergence metrics.
2. **`O1`:** Default CBBA uses tail-reset on removal; results compare that documented baseline against Greedy.
3. **`V6`:** Simultaneous silence is protected for `>=3` robots, but staggered heartbeats and 2-robot teams prior to `unreachable_timeout` remain edge cases.
4. **CRN:** Initial robot/task scenes are strictly matched per seed, while `loss_rng`/`latency_rng` are traffic-coupled per hop.
5. **`peak_rss_mb`:** Process-lifetime high-water mark inside a sequential `BatchRunner` process (not per-trial peak).
6. **`A1-D5` / `V8`:** Lock-induced same-epoch dual ownership and cross-peer `EXPIRED` vs `COMPLETED` separation remain documented characteristics.

---

## 9. Completed Follow-Up — P3-G & P3-G-CAP (Non-Clique Liveness Mitigation, `620` trials, 2026-12-31)

Full investigation, root-cause trace, 4-way design comparison, and statistical tables live in [NON_CLIQUE_EPOCH_STORM_REPORT.md](file:///home/biswa/Projects/Resilient/NON_CLIQUE_EPOCH_STORM_REPORT.md).

- **Metrics schema fix:** Added native `topology`, `comm_range`, `k_neighbors`, `indirect_liveness_mode`, and `never_heard_cap_unreachable` columns to `metrics.py`, `aggregation.py`, and `reports.py` (`tests/unit/test_topology_metric.py`, 5/5 passed).
- **Opt-in implementation:** Added `indirect_liveness_mode` (`"none" | "indirect_veto" | "liveness_gossip"`), `never_heard_cap_unreachable`, and `liveness_gossip_veto_window` to `FailureDetectionConfig` (defaults preserve baseline behavior). Fixed hidden `96 B` flat `HEARTBEAT` billing in `decision_engine.py` by passing explicit `size_bytes = 96 + 12 * len(liveness_map)` in `liveness_gossip` mode (`tests/integration/test_indirect_liveness.py`, 3/3 passed).
- **Batches (`seeds 0–19`, `cbba`, `fixed`, `wait_until_confirmed`, `8r/28t/260t`, `comm_range=45.0`, `git_commit=f31e716`, `O2` & `O3` exact `620/620`):**
  - `experiments/results/phase3_20seed_liveness/`: `540` trials, **`462.95s` wall** (`437.45s` sim, `195.21 MB` HWM RSS).
  - `experiments/results/phase3_20seed_liveness_cap/`: `80` trials, **`67.41s` wall** (`64.04s` sim, `187.89 MB` HWM RSS).
  - **Total:** `620` trials, **`530.36s` (`8m 50s`) wall**. Analysis outputs: `experiments/analysis/phase3_20seed_liveness/{combined_results.csv,liveness_stratified_summary.json}`.
- **Baseline parity verified:** `phase3_20seed_liveness` `mode="none"` matches P3-D `cbba` identically (**`max_abs_diff = 0.0` across `120/120` matched rows**).
- **Headline outcomes (`liveness_gossip - none`, Holm-adjusted, `n = 20`):**
  - **`k_nearest`:** Eliminated 100% of false declarations & `ahe` yields (`baseline`: `39.60 → 0.00`, `ahe 108.90 → 0.00`, `p_holm ≤ 2.08e-12`; `permanent_failure`: `29.40 → 0.00`, `undetected 0.85 → 0.00`).
  - **`range`:** Cut `baseline` `ffd` by `-80.3%` (`39.60 → 7.80`, `p_holm = 1.58e-7`) and `ahe` by `-99.3%` (`107.55 → 0.70`, `p_holm = 3.54e-12`); remaining `7.80` occurs during the `18.4%` ticks when `range=45.0` splits into disconnected islands.
  - **Efficiency & radio overhead:** Improved `work_efficiency` (`+0.0357` to `+0.0473`, `p_holm ≤ 0.0245`) and produced **net radio byte savings** (`-10,110` to `-17,566 B/task`, `p_holm ≤ 2.29e-5`) in **all 6 sparse cells**, despite explicit `+1,185` to `+1,402 B/task` (`~2%`) gossip overhead on `full`.
  - **Recovery & detection delay:** Sped up `recovery_detection_time_mean` on `reconnection` (`-5.55t` `k_nearest`, `-4.63t` `range`, `p_holm ≤ 1.55e-3`). On `permanent_failure`, removed pre-failure timeout bias (`49.09/44.83 → 55.64/54.82` unbiased ticks, `undetected = 0.00`). `tcr` diffs (`+0.0018` to `+0.0107`) were not Holm-significant (`p_holm = 1.0`, ceiling effect).

---

## 10. Next Development Milestone — P3-F: Detector × Policy × Topology Under Bandwidth Constraints (Planned, Not Started)

> **Scope note:** Planning specification only. Do **not** launch P3-F experiments until resuming Phase 3 development.

### 10.1 Motivation & Research Questions
P3-B showed detector separation under `bursty_packet_loss` (`full`), P3-C showed weak policy spread under `fixed` + `full`, and P3-G proved `liveness_gossip` eliminates the non-clique CBBA epoch-bump storm at `N = 8` with **unconstrained bandwidth** (`bandwidth_enabled = False`). Because `HEARTBEAT` carries `priority = 0` (highest rank, `message.py:29`) and `liveness_gossip` adds `12 * len(liveness_map)` explicit bytes per frame, tight bandwidth and larger fleets could invert the observed trade-off. P3-F answers:

1. **Fleet scaling & byte overhead:** How do `liveness_gossip` vs `indirect_veto` vs `none` scale in false declarations, `ahe` yields, radio bytes/task, and CPU runtime at `N ∈ {8, 16, 24}` robots?
2. **Bandwidth starvation:** Under `bandwidth_enabled = True` (`bandwidth_policy ∈ {"priority", "fifo"}` and tight `max_bytes_per_tick`), does priority-0 `liveness_gossip` `HEARTBEAT` traffic preempt priority-5 `CBBA_CONSENSUS` or priority-6 `TASK_UPDATE` frames, degrading `task_completion_rate` or `mission_completion_time`?
3. **Detector × Policy interaction:** Outside the conservative `fixed` + `full` regime, how do fast/adaptive detectors (`immediate`, `adaptive_ewma`, `consensus`, `classifier`) interact with reallocation policies (`immediate_on_suspect`, `lease_expiry`, `wait_until_confirmed`) on non-clique topologies (`range`, `k_nearest`)?
4. **Channel loss + detour interaction:** Under `bursty_packet_loss` and `temporary_disconnection` on sparse graphs, does `liveness_gossip` still avoid pre-failure timeout bias without hiding real failures or delaying recovery?

### 10.2 Controlled Variables & Required CLI Prerequisites
- **Exact config fields targeted:**
  - `CommunicationConfig`: `topology` (`full`, `range`, `k_nearest`), `comm_range`, `k_neighbors`, `bandwidth_enabled`, `max_bytes_per_tick`, `max_messages_per_tick`, `bandwidth_policy`.
  - `FailureDetectionConfig`: `detector`, `indirect_liveness_mode` (`none`, `indirect_veto`, `liveness_gossip`), `liveness_gossip_veto_window`, `never_heard_cap_unreachable`.
  - `RecoveryConfig`: `reallocation_policy` (`immediate_on_suspect`, `lease_expiry`, `wait_until_confirmed`).
- **Fixed mission constants (matched across cells):** `algorithm="cbba"` (optional matched `greedy` reference slice on `bandwidth_enabled=True`), `cost_min=12.0`, `cost_max=26.0`, `deadline_fraction=0.6`, `deadline_min=90`, `deadline_max=240`, `duration_ticks=260` (scale `num_tasks = round(3.5 * N)` or document fixed task density explicitly), matched `seeds = 0..19` (`n = 20`) where runtime permits (`n = 10` pilot first for `N = 24`).
- **CLI prerequisite before execution:** `scripts/run_experiment.py` does not yet expose `--bandwidth-enabled`, `--max-bytes-per-tick`, `--max-messages-per-tick`, `--bandwidth-policy`, or `--k-neighbors`. Add those optional flags (defaulting to current config values) with unit tests in `tests/unit/test_run_experiment_cli.py` and pass `scripts/validate.py` before running P3-F.

### 10.3 Staged Matrix & Baseline Comparisons
Keep runs sequential and memory-bounded (`8 GB RAM`, CPU-only i5-1240P):

| Stage | Purpose | Factors | Baseline Anchor | Budget |
|---|---|---|---|---|
| **P3-F1** (Interaction, `N=8`) | Detector × Policy × Topology under loss & isolation | `4` detectors (`immediate`, `adaptive_ewma`, `consensus`, `classifier`) × `3` policies (`immediate_on_suspect`, `lease_expiry`, `wait_until_confirmed`) × `2` topologies (`full`, `range`) × `2` scenarios (`bursty_packet_loss`, `temporary_disconnection`) × `2` liveness (`none`, `liveness_gossip`) | Matched P3-B/P3-G `none` + `full` cells | `960` trials (`n=20`); screen `n=5` first (`240`) |
| **P3-F2** (Bandwidth & Scale) | Gossip byte pressure & fleet scaling | `N ∈ {8, 16, 24}` × `2` topologies (`full`, `k_nearest`) × `3` liveness (`none`, `indirect_veto`, `liveness_gossip`) × `2` bandwidth regimes (`off`, `on` e.g. `max_bytes_per_tick ∈ {1024, 2048, 4096}`) on `baseline` + `permanent_failure` | Unconstrained `bandwidth_enabled=False`, `indirect_liveness_mode="none"` | Pilot `n=3` at `N=24` first to measure actual wall time before committing to `n=10–20` |

### 10.4 Required Metrics & Analysis
- **Failure detection:** `false_failure_declaration_count`, `fd_fpr`, `fd_fdr`, `fd_fnr`, `detection_delay_mean`, `undetected_failure_observer_pairs`.
- **Recovery & coordination:** `recovery_detection_time_mean`, `unrecovered_observer_pairs`, `post_reconnection_recovery_rate`, `stale_yield_allocator_higher_epoch`, `task_release_events`, `duplicate_assignment_episodes`, `unique_lease_expirations`.
- **Mission & efficiency:** `task_completion_rate`, `mission_completion_time`, `tasks_expired`, `work_efficiency`, `wasted_work_units`.
- **Communication & bandwidth (`O3`):** `comm_overhead_radio_bytes_per_task`, `radio_tx_count`, `radio_tx_bytes`, `radio_tx_bw_dropped`, `radio_tx_bw_dropped_bytes`, `messages_lost_bandwidth`, `reachable_delivery_ratio`, `channel_delivery_ratio`, `avg_delivery_latency`, `p95_delivery_latency`.
- **Performance:** `wall_time_seconds`, `peak_rss_mb` (process HWM note retained).
- **Statistics:** Paired matched-seed tests (`paired_t`/`d_z` or `wilcoxon_signed_rank`/`rb` via Shapiro-Wilk), Holm-Bonferroni correction within each family, and 95% bootstrap CIs (`seed=12345`).

### 10.5 Experimental Requirements & Exit Criteria
1. Preserve all prior directories (`val_20seed_*`, `phase3_20seed_{alg,det,policy,topo,liveness,liveness_cap}`) read-only; write P3-F strictly to `experiments/results/phase3_20seed_p3f_*` and `experiments/analysis/phase3_20seed_p3f_*`.
2. Record `git_commit`, unique `config_hash` & `sim_config_hash`, and `--save-artifacts` for every trial.
3. Verify `O2` disjoint yield sum and all 4 `O3` conservation identities on `100%` of trials (`max_abs_err = 0`).
4. Verify `bandwidth_enabled=False`, `mode="none"` parity against P3-G `none` on overlapping `(N=8, cbba, fixed, wait_until_confirmed)` cells.
5. Do not recommend `liveness_gossip` as a default unless bandwidth-constrained starvation and `N ≥ 16` scaling costs are quantified honestly.

### 10.6 Unresolved Risks to Track in P3-F
- **`HEARTBEAT` priority preemption:** `priority=0` gossip frames may starve `CBBA_CONSENSUS` (`5`) / `TASK_UPDATE` (`6`) under `bandwidth_policy='priority'` at large `N` and tight `max_bytes_per_tick`.
- **Pure-Python runtime scaling:** `O(N^2 |T|)` consensus processing can reach `~77s`/trial at `N=30` `full` with `cbba_consensus_interval=1`; measure pilot timings at `N=16, 24` before launching large sweeps.
- **Unresolved `range` island ambiguity:** Even with `liveness_gossip`, temporary graph cuts (`18.4%` of ticks at `range=45.0`) still cause legitimate partition ambiguity.
- **Detector/gossip threshold interaction:** On `IMMEDIATE` (`10t`), `ADAPTIVE_EWMA`, and `PHI_ACCRUAL`, `liveness_gossip_veto_window` defaults to `max(confirmed_fail_timeout, 4 * heartbeat_interval)`; sensitivity to that window is untested.
- **Pre-existing modeling caveats:** `O1` tail-reset default, `A1-D1` uncapped CBBA DMG violation/cycle, `A1-D5` lock dual ownership, `V6` staggered-heartbeat/2-robot edge cases, `tcr` ceiling effect, and traffic-coupled channel CRN remain unchanged.
- **Optional parallel check:** P3-E Bernoulli loss-rate dose-response sweep (`240` trials, `~2–3 min`) remains optional and unexecuted.
