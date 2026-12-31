# RESILIENT — Persistent Project Context

> **Workflow Rule:** Read this file at the start of each new session before scanning the codebase. Update only the sections affected when files change.

## 1. Project Purpose

Research-grade, CPU-only, deterministic multi-agent simulation framework for investigating **Decentralized Multi-Agent Coordination Under Unreliable Communication** — specifically distinguishing temporary communication failures from permanent robot failures and recovering without unnecessary mission disruption.

No algorithm in this repository is claimed to be novel or superior without experimental evidence.

## 2. Environment & Constraints

- OS: Ubuntu 24.04.5 LTS (noble)
- CPU: 12th Gen Intel Core i5-1240P (12 cores / 16 threads)
- RAM: 7.5 GiB total (~1.5 GiB available during initial audit), 4.0 GiB swap
- Disk: Linux root partition `/dev/nvme0n1p5` — 80 GB total, 24 GB free (note: differs from nominal 1 TB SSD spec; keep dependencies minimal)
- Python: 3.12.3 (`.venv` at `/home/biswa/Projects/Resilient/.venv`)
- GPU: NVIDIA GeForce GTX 1650 Mobile / Max-Q (4096 MiB, driver 595.99.02) — NOT required; core framework is 100% CPU-based
- Git: 2.43.0, local repo on branch `main`, remote `origin` = `https://github.com/Biswa-007/resilient.git` (public; baseline `daf1e82`, MIT `LICENSE` `f31e716`, plus Phase 3 pause checkpoint on `main`).
- Shipwright MCP: `resilient` registered in `/home/biswa/.config/shipwright/config.json`.
- `LICENSE`: MIT License (`Copyright (c) 2026 Biswajeet Das`), committed at `f31e716` and verified on GitHub.

## 3. Architecture (Acyclic Layered Design)

- Layer 0: `utils/` (`logging.py`, `validation.py`)
- Layer 1: `core/{configuration,events}.py`, `environment/{obstacles,zones,map,world}.py`, `tasks/{task_state,task}.py`, `agents/{capabilities,battery,robot_state}.py`, `communication/message.py`, `fault_detection/suspicion_state.py`
- Layer 2: `tasks/{task_manager,task_generator}.py`, `communication/{packet_loss,latency,bandwidth,topology,partitions,message_queue}.py`, `fault_detection/{heartbeat,timeout,adaptive_timeout,failure_classifier}.py`, `coordination/{base_allocator,consensus,assignment_manager}.py`, `recovery/{task_lease,task_reallocation,handoff,reconciliation}.py`
- Layer 3: `communication/network.py`, `fault_detection/failure_monitor.py`, `coordination/{greedy,cbba}.py`, `agents/{perception,decision_engine,robot}.py`
- Layer 4: `core/{state,scheduler,simulation}.py`
- Layer 5: `experiments/{seeds,scenarios,runner,batch_runner}.py`, `evaluation/{metrics,statistics,aggregation,reports}.py`
- Layer 6: `visualization/{theme,replay,state_manager,charts,simulation_view,network_view,dashboard}.py` + `visualization/views/*` (10 pages), `scripts/{run_simulation,run_experiment,analyze_results,validate}.py`, `.github/workflows/ci.yml`

Documentation:
- `docs/ARCHITECTURE.md`
- `docs/DASHBOARD_ARCHITECTURE.md`
- `docs/SIMULATION_REPLAY.md`
- `docs/ALGORITHMS.md`
- `docs/COMMUNICATION_MODEL.md`
- `docs/FAILURE_MODEL.md`
- `docs/EXPERIMENT_DESIGN.md`
- `docs/RESEARCH_NOTES.md`
- `docs/VALIDATION_REPORT.md`
- `PHASE_2_SCIENTIFIC_AUDIT.md`
- `PHASE_2_METRIC_DICTIONARY.md`
- `PHASE_2_REPRODUCIBILITY_REPORT.md`
- `PHASE_3_EXPERIMENT_PLAN.md`
- `NON_CLIQUE_EPOCH_STORM_REPORT.md`

## 4. Dependencies

Pinned in `requirements.txt` (installed inside `.venv`, 912 MB total):
- Core: `numpy==2.6.0`, `scipy==1.18.1`, `pandas==3.1.2`, `networkx==3.7`, `pydantic==2.14.4`, `pyyaml==6.0.5`
- Visualization: `matplotlib==3.11.2`, `plotly==7.3.0`, `streamlit==1.69.0`
- Dev/Test: `pytest==9.2.0`, `pytest-cov==7.1.0`, `ruff==0.17.8`, `mypy==2.5.0`
- Build: `setuptools`, `wheel` (editable install `resilient-sim==0.1.0`)

## 5. Key Implementation Decisions

- **Discrete-time engine** (`dt=1.0 s` default, 1000 ticks default, integer ticks) with fixed causal phase order per tick and `min_delay=1` default.
- **Lease-time semantics (`V7`)**: Remote `LEASE_RENEW` durations are measured from issuance time (`issue_tick = min(msg.send_time, tick)`), never arrival tick; expired leases/renewals, stale epochs, and same-epoch non-owners are rejected; `last_renewed_tick` and `expires_at` advance monotonically.
- **Strict agent locality**: `RobotAgent` holds zero references to `SimulationEngine`, `World`, `TaskManager`, or sibling `RobotAgent` instances. Decisions consume only `LocalObservation` + delivered `Message`s.
- **CBBA fidelity**: Implements Choi, Brunet & How (2009) bundle/path construction, diminishing marginal gain time-discounted scoring, exact Table I conflict resolution, and cascading bundle release on outbid. Documented extensions: deterministic `robot_id` tie-breaking, epoch-versioned recovery releases, completed-task tombstones, optional execution lock on `IN_PROGRESS` tasks (`cbba_lock_in_progress=True` shields against same-epoch CBBA outbids/resets only — never against strictly newer epochs or completion tombstones; a lock is NOT permanent ownership).
- **Drop-cause separation**: Mutually exclusive network drop counters (`lost_sender_failed`, `lost_receiver_failed`, `lost_partition`, `lost_range`, `lost_bandwidth`, `lost_channel`, `lost_ttl`).
- **Metric exactness**: Explicitly separates `fd_fpr = FP/(FP+TN)`, `fd_fdr = FP/(TP+FP)`, `fd_fnr = FN/(TP+FN)`, and `false_failure_declaration_count`. `compute_run_metrics()` natively emits `topology`, `comm_range`, `k_neighbors`, `indirect_liveness_mode`, and `never_heard_cap_unreachable` (stratified in `aggregation.py` and `reports.py`).
- **Opt-in indirect liveness (`FailureDetectionConfig`)**: Defaults `indirect_liveness_mode="none"`, `never_heard_cap_unreachable=False`, and `liveness_gossip_veto_window=None` preserve baseline reproducibility. `liveness_gossip` piggybacks monotonic `peer_id -> origin_send_tick` on `HEARTBEAT` (`max()` merge, rejects self and `origin_tick > received_tick`, cleared in `reset_for_recovery()`), caps only at `UNREACHABLE` so `V6`'s `_reachable_peers()`/`_active_peer_count()` stay strictly 1-hop, guards `_check_peer_task_reallocation()`, and passes explicit `size_bytes = DEFAULT_MESSAGE_BYTES[HEARTBEAT] + 12 * len(liveness_map)` (fixing the omitted `size_bytes` flat `96 B` billing).
- **Sequential batch execution**: Streams incremental CSV rows via `BatchRunner` with `gc.collect()` per run and `--resume` support.
- **No `tabulate` dependency**: Pure-Python Markdown table helper in `evaluation/reports.py`.

## 6. Current Implementation Status

- Stages 0–10 (Initial Implementation & Validation): Done.
- **Independent Validation Audit (2026-12-30)**: Done — see [docs/VALIDATION_REPORT.md](docs/VALIDATION_REPORT.md).
- **RESILIENT V2 Dashboard Redesign (2026-12-30)**: Done — dark-graphite 10-page robotics lab dashboard (`theme.py`, `replay.py`, `state_manager.py`, `views/*`, thin `dashboard.py` router) with full `SimulationEngine` integration, bounded gzip-serializable replay, click-to-inspect 2D tactical map, severed partition-link network view, filtered recovery sequence window, Research Analytics Pareto frontiers, and System Diagnostics. Simulation engine & validated algorithms untouched. See [docs/DASHBOARD_ARCHITECTURE.md](docs/DASHBOARD_ARCHITECTURE.md) and [docs/SIMULATION_REPLAY.md](docs/SIMULATION_REPLAY.md).
- **RESILIENT V3 — Phase 0 (Baseline Freeze & Project Health, 2026-12-30)**: Packaging/test hygiene completed without modifying simulation semantics. Diagnosed `PYTHONPATH=""` root cause (`~/.bashrc:118` sources `/opt/ros/jazzy/setup.bash`, injecting 7 ROS `pytest11` plugins; `resilient-sim` itself and all runtime deps load cleanly from `.venv`/`src/`). Added ROS `pytest11` plugin exclusions to `pyproject.toml`, canonical runner `scripts/validate.py`, and `.github/workflows/ci.yml`. Verified in both main `.venv` and a clean copied checkout (`.venv` created from scratch). (Later published as `daf1e82` + MIT `LICENSE` `f31e716`.)
- **RESILIENT V3 — Phase 1A (Ownership Consistency, 2026-12-31)**: Fixed `V1` (allocator-to-local epoch sync via `BaseAllocator.get_task_epochs()`), `V2` (strict `new_epoch > current_epoch` idempotent release semantics), `V3` (stale reconciliation protection + `force_yield_task()` epoch/bid preservation), and `V8` (monotonic earliest `(completed_at, completed_by)` completion across `local_tasks`, allocator tombstones, `winning_agents`, and `AssignmentManager`).
- **RESILIENT V3 — Phase 1B (Handoff & Execution Safety, 2026-12-31)**: Fixed `V4` (accepted handoff adoption into CBBA bundle/path + marginal bid + Greedy `_current_task`, requester `_yielded_epochs` guard, `HANDOFF_REQUEST` idempotency, stale/delayed `HANDOFF_ACK` epoch/owner check, `AssignmentManager` sync) and `V5` (execution lock shields `IN_PROGRESS` tasks from same-epoch CBBA outbids/resets via `BaseAllocator.set_active_lock()`, eliminating the 1-tick lag and `_sync_local_tasks_from_allocator()` demotion while keeping higher-epoch overrides & tombstones authoritative). Also fixed a subtle `>=` → `>` bug in Phase 1A's `_mark_task_completed_local()` caught by Phase 1B testing.
- **RESILIENT V3 — Phase 1C (Self-Isolation, Lease Timing & Reconciliation State, 2026-12-31)**: Fixed `V6` (team-wide detector unanimity check in `FailureMonitor.is_self_isolated()` for teams with `>= 2` peers), `V7` (issuance-time `LEASE_RENEW` semantics with expiry, stale-epoch, and monotonic `last_renewed_tick` guards), and `V9` (preserve `ASSIGNED`/`IN_PROGRESS`, `assigned_at`, `assigned_tick`, active lock, and bid on same-owner reconciliation). Completes all 9 verified defects `V1`–`V9`. Stopped before Phase 2.
- **RESILIENT — Phase 2 (Scientific Correctness & Reproducibility, 2026-12-31)**: Completed 5-workstream read-only audit (CBBA, Simulation Engine, Metrics Integrity, Determinism/Replay, Independent Verification) and applied targeted fixes without touching historical `experiments/results/` or `experiments/analysis/`. Fixed `A1-D2/D3/D4/D6/D7/D8/D9/D10`, corrected 10 `docs/ALGORITHMS.md` discrepancies (esp. `A1-D1` false DMG claim & period-4 cycle at `cbba_travel_cost_weight=0.0`), fixed `A2-D1/D2/D3/D4/D5/D6/D9/D10/D11/D12/D13` (incl. `HeartbeatTracker._origin_tick` reboot window & lock refresh pre-Step-1/post-Step-5), resolved `O2` (`M1` double-count, `_last_reconcile_tx=0`, 7 disjoint `stale_yield_*` counters + `allocator_higher_epoch`) and `O3` (pre-BW failed-sender/self-unicast filter, 4 exact conservation identities, `radio_tx_*`, `reachable_delivery_ratio`, `channel_delivery_ratio`), fixed `M4/M5/M6/M7/M8/M9/M10/M11/M12/M14/M15/M16/M17/M18/M19`, fixed tombstone gossip sync & `RECONCILE_SYNC(EXPIRED)` & `V4` handoff race/affordability & `V1` lease drift, and upgraded replay to `schema_version=1` (`sim_config_hash()`, `new_event_count`, `events_up_to()`, `assignment_consistency_inst`, `dropped_frame_count`, `phi_value`/`evidence_missing`, `verify_hash=True`, `load_replay` sync/rollback, manifest merge). Deliverables: `PHASE_2_SCIENTIFIC_AUDIT.md`, `PHASE_2_METRIC_DICTIONARY.md`, `PHASE_2_REPRODUCIBILITY_REPORT.md`, `tests/integration/test_phase2_scientific_correctness.py`.
- **GitHub Publish & MIT License (2026-12-31)**: Published public repo `Biswa-007/resilient` (`daf1e82`) and added MIT `LICENSE` (`f31e716`).
- **Phase 3 Core Suites Complete (P3-A..P3-D, 2026-12-31)**: Added optional CLI flags to `scripts/run_experiment.py` (4 unit tests, **84 passed, 1 xfailed**). Executed **1,080 matched-seed trials (`seeds 0–19`, `8r/28t/260t`, hardened deadlines/cost, `--save-artifacts`, `git_commit=f31e716`, `O2` & `O3` exact `1,080/1,080`)** in `15m 02s` total: **P3-A** `alg` (`240`, `151s`), **P3-B** `det` (`360`, `365s`), **P3-C** `policy` (`240`, `222s`), **P3-D** `topo` (`240`, `164s`). Historical `val_20seed_*` untouched. See `PHASE_3_EXPERIMENT_PLAN.md` for full results & anomalies.
- **Non-Clique CBBA Epoch-Bump Storm Workstream Complete (P3-G & P3-G-CAP, 2026-12-31)**: Added `topology`/`comm_range`/`k_neighbors`/`indirect_liveness_mode`/`never_heard_cap_unreachable` metrics (`tests/unit/test_topology_metric.py`, 5/5), traced root cause across 20 `baseline` seeds (`95.8%` `k_nearest` / `75.4%` `range` false confirms fired while `_indirect_alive_count > 0`; unthrottled epoch escalation to `ep=23–24`), implemented opt-in `indirect_veto` / `liveness_gossip` / `never_heard_cap_unreachable` + explicit `HEARTBEAT` `size_bytes` billing (`tests/integration/test_indirect_liveness.py`, 3/3), and executed **`620` matched-seed trials** (`phase3_20seed_liveness`: `540`, `462.95s` wall, `195.21 MB` RSS; `phase3_20seed_liveness_cap`: `80`, `67.41s` wall, `187.89 MB` RSS; `git_commit=f31e716`, `O2`/`O3` exact `620/620`, `mode="none"` parity vs P3-D `cbba`: `max_abs_diff = 0.0` across `120/120` rows). See [NON_CLIQUE_EPOCH_STORM_REPORT.md](file:///home/biswa/Projects/Resilient/NON_CLIQUE_EPOCH_STORM_REPORT.md).

## 7. Completed Tests & Measured Benchmarks

- **Static checks**: `ruff check src tests scripts` (All checks passed), `mypy src` (Success: no issues found in 83 source files).
- **Test suite**:
  - Pre-audit full suite: 37 passed in 136.29s, 82% coverage.
  - Post-audit non-performance suite: 42 passed in 10.06s.
  - Post-V2 non-performance suite (`PYTHONPATH="" .venv/bin/pytest -m "not performance"`): **46 passed** (42 prior + 4 new suites in `tests/unit/test_dashboard_v2.py` covering session lifecycle, replay truncation & gzip roundtrip, partition visualization, Pareto frontier math, empty data, bounded memory, and `AppTest` across all 10 pages in both `READY` and `COMPLETED` states).
  - **V3 Phase 0 canonical validation (main `.venv`, host `PYTHONPATH` intact)**: `.venv/bin/python scripts/validate.py` → Ruff PASS (`0.09s`), Mypy PASS (`1.26s`, 83 files), full Pytest **50 passed in 56.59s** (58.74s step, incl. 4 performance benchmarks).
  - **V3 Phase 0 clean-checkout verification** (copied source tree excluding `.venv`/`.git`/caches/outputs; fresh `python3.12 -m venv .venv`; `pip install -e ".[all]"`): `PYTHONPATH="" pip check` → `No broken requirements found.`; CLI smoke test OK; `python scripts/validate.py` (host `PYTHONPATH` intact) → Ruff PASS (`0.06s`), Mypy PASS (`8.49s`, 83 files), full Pytest **50 passed in 51.15s** (53.04s step). True `git clone` verification pending initial commit approval.
  - **V3 Phase 1A validation**: Added `tests/integration/test_phase1a_ownership_consistency.py` (confirmed 4/4 failed pre-fix, 4/4 passed post-fix). Determinism & post-run consistency check across `CBBA`/`GREEDY` × 5 scenarios (`baseline`, `bursty_packet_loss`, `temporary_disconnection`, `permanent_failure`, `reconnection`, `seed=42`, `8r/20t/250t`, `consensus`): bit-identical metrics & event logs, `ep_lag=0`, `comp_diff=0` on all 10 runs. Canonical `.venv/bin/python scripts/validate.py` → Ruff PASS (`0.07s`), Mypy PASS (`0.73s`, 83 files), full Pytest **54 passed in 48.86s** (50.46s step).
  - **V3 Phase 1B validation**: Added `tests/integration/test_phase1b_handoff_and_locking.py` (confirmed 4/4 failed pre-fix, 4/4 passed post-fix; targeted+related 32/32 passed in `1.68s`). Determinism & post-run consistency sweep (`CBBA`/`GREEDY` × 5 scenarios, `seed=42`, `8r/20t/250t`, `consensus`): 10/10 bit-identical metrics & event logs, `ep_lag=0`, `comp_diff=0`. Canonical `.venv/bin/python scripts/validate.py` → Ruff PASS (`0.03s`), Mypy PASS (`0.34s`, 83 files), full Pytest **58 passed in 45.47s** (47.06s step).
  - **V3 Phase 1C validation**: Added `tests/integration/test_phase1c_isolation_lease_reconcile.py` (confirmed 7/7 failed pre-fix, 7/7 passed post-fix in `0.53s`). Cross-phase targeted suite (`test_phase1c`, `test_phase1b`, `test_phase1a`, `test_cbba_and_greedy`, `test_detection_and_recovery`, `test_validation_regressions`): 38/39 passed on first run before fixing `test_v7` step-7 allocator seeding; rerun 7/7 passed. Determinism & post-run consistency sweep (`CBBA`/`GREEDY` × 5 scenarios, `seed=42`, `8r/20t/250t`, `consensus`): 10/10 bit-identical metrics & event logs, `ep_lag=0`, `comp_diff=0`. Canonical `.venv/bin/python scripts/validate.py` → Ruff PASS (`0.08s`), Mypy PASS (`0.99s`, 83 files), full Pytest **65 passed in 56.73s** (58.84s step).
  - **Phase 2 validation**: Added `tests/integration/test_phase2_scientific_correctness.py` (16 test functions: 15 passing + 1 strict `xfail` documenting `A1-D1` period-4 cycle); updated `test_v6_partial_connectivity_permanent_failure_and_partition` to pin failure at `tick=25` (removing tick-1 `RECONCILE_SYNC` storm let `r2` finish `t0` at tick 60 before default `tick=62` death). Canonical `.venv/bin/python scripts/validate.py` → Ruff PASS (`0.03s`), Mypy PASS (`0.20s`, 83 files), full Pytest **80 passed, 1 xfailed in 55.65s** (`57.39s` step, `0` warnings, incl. 4 performance benchmarks).
  - **Phase 3 CLI validation**: Added `tests/unit/test_run_experiment_cli.py` (4 passed). Canonical `.venv/bin/python scripts/validate.py` → Ruff PASS (`0.03s`), Mypy PASS (`0.19s`, 83 files), full Pytest **84 passed, 1 xfailed in 51.92s** (`53.62s` step, `0` warnings).
  - **Phase 3 P3-A batch**: `experiments/results/phase3_20seed_alg/` (`240` trials, `2m 31s`, `139.97s` summed sim time, `472.53 MB` max HWM RSS, `git_commit=f31e716`, `O2` exact `240/240`, `O3` Identities 1–4 exact `240/240`). Stratified analysis under `experiments/analysis/phase3_20seed_alg/`.
  - **Phase 3 P3-B/C/D batches**: `phase3_20seed_det` (`360` trials, `365s`, `192.55 MB` RSS), `phase3_20seed_policy` (`240` trials, `222s`, `190.45 MB` RSS), `phase3_20seed_topo` (`240` trials, `164s`, `190.59 MB` RSS); all `840/840` verified (`git_commit=f31e716`, `O2` & `O3` Identities 1–4 exact). Stratified analyses under `experiments/analysis/phase3_20seed_{det,policy,topo}/`.
  - **Phase 3 P3-G / P3-G-CAP & non-clique liveness validation**: Added `tests/unit/test_topology_metric.py` (5 passed) and `tests/integration/test_indirect_liveness.py` (3 passed). Executed `phase3_20seed_liveness` (`540` trials, `462.95s` wall, `437.45s` sim, `195.21 MB` RSS) and `phase3_20seed_liveness_cap` (`80` trials, `67.41s` wall, `64.04s` sim, `187.89 MB` RSS); all `620/620` verified (`git_commit=f31e716`, `O2`/`O3` exact, `120/120` P3-D parity `max_abs_diff=0.0`). Canonical `.venv/bin/python scripts/validate.py` → Ruff PASS (`0.04s`), Mypy PASS (`0.28s`, 83 files), full Pytest **92 passed, 1 xfailed in 62.75s** (`64.57s` step, `0` warnings).
- **V2 Replay session benchmark (10r/28t/300t, `snapshot_interval=2`)**: `151` frames, `1,146` events, `2,681.6 KB` estimated frame buffer, `55.1 KB` gzipped `.replay.json.gz`, `1.554s` runtime, `400.2 MB` max RSS (with full visualization imports; standalone engine without replay/viz `~209 MB`).
- **Fresh-process topology profiling (CBBA, 200 ticks, `seed=42`, `range=45`, `k=3`)**:
  - 10r/30t: `full` `1.248s`, `range` `1.191s`, `k_nearest` `1.003s`, `ring` `0.719s` (all `208.9 MB` RSS, `TCR=1.0`, `consistency=1.0`).
  - 20r/60t: `full` `8.950s` (`214.57 MB`), `range` `7.163s` (`211.17 MB`), `k_nearest` `4.321s` (`208.9 MB`), `ring` `3.199s` (`208.9 MB`).
  - (Earlier `pytest --cov` benchmark reported `24.951s` for 20r/60t `full` due to coverage tracing overhead; 30r/90t was `77.440s` under coverage.)
- **20-seed validation experiment suites (8r/28t/260t, hardened deadlines/cost)**:
  - `experiments/results/val_20seed_alg/` (240 trials: CBBA vs Greedy across 6 scenarios)
  - `experiments/results/val_20seed_det/` (360 trials: 6 detectors across 3 scenarios)
  - `experiments/results/val_20seed_policy/` (160 trials: 4 reallocation policies across 2 scenarios)
  - Cross-process reproducibility: `experiments/analysis/val_repro_check.json` (`cross_process_identical: true`).
- **Streamlit UI smoke test**: `AppTest` verified all 8 pages + `Step` + `Apply Config & Reset` (`warnings=0`, zero exceptions). Live Chrome test unavailable (`DevToolsActivePort` missing).

## 8. Bugs Found & Fixed During Validation

Initial build fixes:
1. **Circular import**: `core/__init__.py` eager `SimulationEngine` import -> PEP 562 lazy `__getattr__`.
2. **Task lifecycle on remote completion**: `_mark_task_completed_local` & `TaskManager.record_completion_claim` step through `IN_PROGRESS`.
3. **ROS Jazzy `PYTHONPATH` pollution**: `~/.bashrc:118` sources `/opt/ros/jazzy/setup.bash`, causing `pytest` to auto-load `launch_testing` (`ModuleNotFoundError: lark`) and `launch_ros` (`PluginValidationError`). Fixed in `pyproject.toml` via `-p no:<plugin>` guards for the 7 ROS `pytest11` plugins (`launch_testing`, `launch_ros`, `ament_lint`, `ament_copyright`, `ament_pep257`, `ament_flake8`, `ament_xmllint`). Runtime imports were never shadowed; `PYTHONPATH=""` is no longer needed for `pytest`, `scripts/validate.py`, or CLI scripts (only for `pip check` on ROS-sourced shells).
4. **Type/lint fixes**: `Obstacle` read-only `@property`, covariant `Mapping`, variable shadowing, `_SeqAllocator`.
5. **Performance**: `_fast_copy` in `Message.with_delivery`, inlined `CBBAAllocator.score_path` capability checks, no-op consensus guard, `Counter`-based `assignment_consistency`.

Independent audit fixes (details in `docs/VALIDATION_REPORT.md`):
- **D1**: `CBBAAllocator.handle_message` unlocks `_active_locked_task` on newer-epoch override.
- **D2**: `CommunicationNetwork.deliver_due` drops in-flight frames crossing active partition/isolation; `PartitionManager.set_partition` rejects overlapping groups.
- **D3**: `HeartbeatTracker.record_heartbeat` reconciles late out-of-order seqs via bounded `missing_seqs` and skips bogus `iat` updates.
- **D4**: `FailureMonitor.record_heartbeat` enforces monotonic `_indirect_alive` updates and blocks pre-crash delayed heartbeats from resurrecting `CONFIRMED_FAILED` peers.
- **D5**: `DecisionEngine._apply_reconciliation` clears `active_task_id`, lease, and emits `STALE_ASSIGNMENT_YIELDED` when higher-epoch reconciliation releases task to `None`.
- **D6**: `DecisionEngine.step` (`LEASE_RENEW`) refuses same-epoch ownership hijack and syncs allocator on higher-epoch takeover.
- **D8**: `compute_run_metrics` counts `len(inc.expected_observers)` for completely undetected failures.
- **D9**: `generate_report` applies `holm_bonferroni` across reported pairwise tests.
- **D13**: `attach_baseline_degradation` matches baseline across multi-valued `detector`/`num_robots`.
- **D14**: `_handle_task_update` and `_check_peer_task_reallocation` guard `lt.release` against `UNASSIGNED -> UNASSIGNED`.
- **D15 / D16**: `dashboard.py` replaces deprecated `use_container_width=True` with `width="stretch"` and auto-selects a multi-level comparison column on Page 8.

Phase 1A ownership-consistency fixes (`tests/integration/test_phase1a_ownership_consistency.py`):
- **V1**: Added non-abstract `BaseAllocator.get_task_epochs()` (overridden in `CBBAAllocator` and `GreedyAllocator`). `DecisionEngine._sync_local_tasks_from_allocator()` now propagates higher allocator epochs into `local_tasks`, `LeaseManager` (removing stale leases when `owner is None`, granting/replacing on owner or epoch advance), and `AssignmentManager` — without auto-renewing unchanged leases.
- **V2**: Changed `DecisionEngine._handle_task_update()` to compare `incoming_epoch > max(lt.epoch, alloc_epoch)` and update `AssignmentManager` on release; changed `CBBAAllocator.notify_task_released()` and `GreedyAllocator.notify_task_released()` from `>=` to strict `>` so duplicate, stale, and post-reassignment releases are idempotent no-ops; `_check_peer_task_reallocation()` bumps from `max(lt.epoch, alloc_epoch) + 1`.
- **V3**: `DecisionEngine.step()` syncs allocator epochs before `reconcile_payload()`, `_apply_reconciliation()` skips non-terminal outcomes with `winning_epoch < max(lt.epoch, alloc_epoch)`, and `CBBAAllocator`/`GreedyAllocator.force_yield_task()` ignore `new_epoch < cur_epoch` and preserve bids when `(new_epoch, winning_owner)` matches current winner.
- **V8**: `CBBAAllocator.notify_task_completed()`, `GreedyAllocator.notify_task_completed()` (new `_completed_records`), and `DecisionEngine._mark_task_completed_local()` enforce monotonic earliest `(completed_at, completed_by)` across `local_tasks`, tombstones, `winning_agents`, and `AssignmentManager` (preserving alternate claims in `completion_claims` and avoiding `EXPIRED -> COMPLETED` overwrite). `_apply_reconciliation()` routes `conflict_both_completed` through `_mark_task_completed_local()`.

Phase 1B handoff & execution-lock fixes (`tests/integration/test_phase1b_handoff_and_locking.py`):
- **V4**: `CBBAAllocator.force_yield_task()` adopts `winning_owner == self.robot_id` at `bundle[0]`/`path[0]` (and `step()` computes its real positive marginal-gain bid when `winning_bids <= 0.0`), while recording `_yielded_epochs[tid] = new_epoch` when yielding to a peer so Step 4 cannot immediately re-steal the task at its placeholder `0.0` bid. `GreedyAllocator.force_yield_task()` sets `_current_task = task_id` on adoption. `DecisionEngine._handle_handoff_request()` validates epoch/owner compatibility, replies idempotently via `_accepted_handoffs` on duplicate requests, and syncs `AssignmentManager`; `HANDOFF_ACK` guards against stale/completed/non-owned ACKs, syncs `AssignmentManager`, and clears the active lock.
- **V5**: Added non-abstract `BaseAllocator.set_active_lock()` (implemented on `CBBAAllocator`) called in `DecisionEngine.step()` before `handle_message()` to remove the 1-tick lock-registration lag after Step 5 transitions to `IN_PROGRESS`. `CBBAAllocator.handle_message()` ignores same-epoch CBBA outbids/resets on `_active_locked_task` while still allowing strictly newer epochs (`ek > ei`) and completion tombstones to preempt the lock (and clears `_active_locked_task` on release/completion/yield/reset).
- **V8 follow-up**: In `DecisionEngine._mark_task_completed_local()`, changed early return from `>=` to `>` so exact-match local completion right after `task.advance()` still immediately updates allocator tombstones, clears `_active_locked_task`, updates `AssignmentManager`, and appends to `state.completed_tasks`.

Phase 1C self-isolation, lease timing & reconciliation-state fixes (`tests/integration/test_phase1c_isolation_lease_reconcile.py`):
- **V6**: Added `FailureMonitor._active_peer_count()` and updated `is_self_isolated()` so teams with `>= 2` known peers trigger self-isolation immediately once all known peers leave `{HEALTHY, RECOVERED}`, closing the lag window under fast detectors (`IMMEDIATE`, `ADAPTIVE_EWMA`, `PHI_ACCRUAL`) and `FIXED` + `immediate_on_suspect` while preserving partial-connectivity reassignment, reconnection, permanent-failure recovery, and 2-robot behavior (`len(assessments) == 1`).
- **V7**: Documented issuance-time lease semantics (`issue_tick = min(msg.send_time, tick)`). `DecisionEngine` `LEASE_RENEW` handler now rejects `epoch < effective_epoch`, renewals whose issuance window expired in transit (`tick > issue_tick + lease_duration + grace_period`), and same-epoch renewals on already-expired leases (`leases.is_expired(tid, tick)`), passes `issue_tick` to `LeaseManager.grant_or_renew()`, and clears `set_active_lock(None)` on higher-epoch yield. `LeaseManager.grant_or_renew()` updates `last_renewed_tick` monotonically via `max(...)`.
- **V9**: `DecisionEngine._apply_reconciliation()` preserves `lt.state` (`ASSIGNED`/`IN_PROGRESS`), `lt.assigned_at`, `AssignmentRecord.assigned_tick`, and the active lock on same-owner non-terminal reconciliation (clamping `progress` to `[lt.progress, execution_cost]` and only replacing missing/stale-epoch/wrong-holder leases), while cross-owner takeover still runs `lt.assign()` and resets `progress` to `outcome.winning_progress`.

## 9. Known Limitations

- Discrete 2D point-mass kinematics (no inertia, slip, or continuous inter-robot collision avoidance).
- `EvidenceBasedFailureClassifier` is an extensible heuristic baseline, not a validated learned/novel detector.
- Consensus verification cannot distinguish a clean symmetric multi-node partition from simultaneous death of an entire sub-group without extra evidence (empirically visible in `detector_suite`: cuts Scenario D false declarations from 14 -> 7 by protecting self-isolated `r3`, while connected peers still agree `r3` is down).
- 30-robot full-mesh CBBA with `cbba_consensus_interval=1` is still ~77s for 200 ticks (pure Python `O(N^2 |T|)` message processing); increasing `cbba_consensus_interval` or using `range`/`k_nearest` topologies speeds up large fleets substantially.
- Bandwidth limiter counts outbound broadcast frames once per radio transmission before fanout, while channel loss/latency apply per hop.
- At horizon end, in-flight messages sent on tick `T-1` remain undelivered (`delivery_ratio ~0.9983` in baseline instead of `1.0000`, tracked explicitly via `messages_in_flight_at_end`).
- **`A1-D1` CBBA DMG violation & cycle**: Pure time-discounted path scoring violates DMG even at `cbba_travel_cost_weight = 0.0` (verified `+7.8529` violation and period-4 cycle at `R=3, T=6, L=4, d=0.995`; `23/600` non-converging at `1.0`). No global optimality or static convergence guarantee without DMG/monotone bid capping.
- **`A1-D5` lock dual ownership**: `cbba_lock_in_progress=True` can sustain same-epoch dual ownership against higher-bidding peers until tombstone or epoch bump.
- **`V6` remaining edge cases**: Staggered heartbeats before complete isolation and 2-robot teams prior to `unreachable_timeout` can still trigger premature release.
- **`V8` terminal split**: Local `EXPIRED` is protected from flipping to `COMPLETED`, but `consensus.completed_tasks` remains separate from `EXPIRED` across peers.
- **Traffic-coupled channel CRN & `peak_rss_mb` HWM**: Initial scene CRN is identical across algorithms, but `loss_rng`/`latency_rng` consume per hop (varying with traffic volume). `ru_maxrss` is process-lifetime high-water mark.
- **Streamlit views**: `ReplayRecording.events_up_to()` exists; the 6 Streamlit views still use `<= frame.tick` (UI untouched in Phase 2).
- **Dashboard playback**: `dashboard.py` auto-advance uses `time.sleep(0.08) + st.rerun()`.
- **Pre-existing engine notes**: `min_delay=0` still delivers at `tick+1` (`latency=0`); `duplicate_completion_policy` only runs `first_claim_wins`; `tm.reassignment_count` unused; `deliver_due` skips `topology.are_connected`; `drop_inboxes_for` leaves `total_delivered` unchanged; `TaskState.BLOCKED` unreachable; symmetric partitions only; `SET_PACKET_LOSS` replaces GE/distance loss model.

## 10. Research Assumptions

See `docs/RESEARCH_NOTES.md`, `docs/ALGORITHMS.md`, `docs/FAILURE_MODEL.md`, `PHASE_2_SCIENTIFIC_AUDIT.md`, and `PHASE_2_METRIC_DICTIONARY.md`.

## 11. Outstanding Work

- **Phase 3 Completed & Paused (P3-A..P3-D + P3-G / P3-G-CAP, `1,700` trials, `seeds 0–19`):** Full results in [PHASE_3_EXPERIMENT_PLAN.md](file:///home/biswa/Projects/Resilient/PHASE_3_EXPERIMENT_PLAN.md) (§7–§9) and [NON_CLIQUE_EPOCH_STORM_REPORT.md](file:///home/biswa/Projects/Resilient/NON_CLIQUE_EPOCH_STORM_REPORT.md). Headline finding: opt-in monotonic `liveness_gossip` eliminated 100% of `k_nearest` false confirmations/epoch storms (`39.60 → 0.00`, `ahe 108.90 → 0.00`), cut `range` `ffd` by `-80.3%` (`ahe` `-99.3%`), improved `work_efficiency` (`+0.0357` to `+0.0473`), and saved `10,110–17,566 B/task` in all 6 sparse cells (`mode="none"` parity vs P3-D `cbba`: `max_abs_diff = 0.0`, `120/120` rows).
- **Exact Next Milestone (Planning Only — Not Started): P3-F: Detector × Policy × Topology Under Bandwidth Constraints** (see [PHASE_3_EXPERIMENT_PLAN.md](file:///home/biswa/Projects/Resilient/PHASE_3_EXPERIMENT_PLAN.md) §10). Priorities: (1) add optional `--bandwidth-enabled`, `--max-bytes-per-tick`, `--max-messages-per-tick`, `--bandwidth-policy`, `--k-neighbors` CLI flags to `scripts/run_experiment.py`; (2) test `liveness_gossip` scaling at `N ∈ {8, 16, 24}` and priority-0 `HEARTBEAT` starvation of `CBBA_CONSENSUS` (`5`) / `TASK_UPDATE` (`6`) under tight `max_bytes_per_tick`; (3) evaluate `{immediate, adaptive_ewma, consensus, classifier} × {immediate_on_suspect, lease_expiry, wait_until_confirmed} × {full, range}` under `bursty_packet_loss` and `temporary_disconnection` (`O2`/`O3` exact, Holm-adjusted paired tests). Optional **P3-E** Bernoulli loss sweep (`240` trials) remains unexecuted.
- Optional research follow-ups: monotone bid capping (`A1-D1`), `O1` tail-retention ablation flag, stateless hop-level CRN, `V6` staggered-heartbeat quorum, and heterogeneous-battery accepted-handoff scenario.
- Subsequent V3 phases (pending): focused 4-section demo (`RUN`, `INSPECT`, `EVIDENCE`, `DIAGNOSTICS` + 3 presets + `st.fragment` playback + migrate views to `events_up_to()`), Playwright browser QA, README rewrite, `docs/V3_RELEASE_REPORT.md`.
- Optional future extensions: communication-aware allocator (`ExperimentalAllocatorBase`), learned failure classifier (`FailureClassifier`), ROS 2 / Gazebo adapters, V4 3D web frontend (React/TS/Three.js/FastAPI/WebSockets).

## 12. Commands

```bash
source .venv/bin/activate
python scripts/validate.py        # canonical: ruff + mypy + full pytest (incl. performance)
python scripts/validate.py --fast # skip performance benchmarks
python scripts/validate.py --cov  # include coverage report
python scripts/run_simulation.py --scenario temporary_disconnection --algorithm cbba --detector consensus --seed 42
python scripts/run_experiment.py --scenarios baseline random_packet_loss bursty_packet_loss temporary_disconnection permanent_failure network_partition reconnection --algorithms cbba greedy --detectors fixed --seeds 3 --output-dir experiments/results/demo
python scripts/analyze_results.py --results experiments/results/demo/results.csv --output-dir experiments/analysis/demo
streamlit run src/resilient/visualization/dashboard.py
```

