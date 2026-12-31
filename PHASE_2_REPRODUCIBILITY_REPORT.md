# RESILIENT — Phase 2 Reproducibility & Replay Report

Audited by Agent 4 (Determinism, Recording & Replay), remediated and verified in Phase 2.

---

## 1. Environment & Provenance

Verified directly in `.venv/bin/python`:
- **Python:** 3.12 (`PYTHONHASHSEED`-invariant across audited matrix)
- **NumPy:** `2.6.0`
- **Pydantic:** `2.14.4`
- **SciPy:** `1.18.1`
- **Pandas:** `3.1.2`
- **NetworkX:** `3.7`
- **Streamlit:** `1.69.0`
- **Pytest:** `9.2.0`
- **Git state:** 0 commits, 0 tags, 0 remotes (`_git_commit_hash()` returns `None` until an approved baseline commit is created).
- **Hardware:** Ubuntu 24.04, CPU-only simulation (Intel i5-1240P, 8 GB RAM).

---

## 2. Determinism & `PYTHONHASHSEED` Matrix

All random streams derive deterministically from `np.random.SeedSequence(config.seed).spawn(4)` (`task_rng`, `robot_rng`, `loss_rng`, `latency_rng`; Phase 2 removed unused `child_seqs[4..5]`). Cross-process SHA-256 over robots, tasks, network stats (incl. full `latencies`), `compute_run_metrics()`, and complete `EventLog` dicts (`seed=42, 8r, 20t, 150t`, `PYTHONHASHSEED ∈ {1, 9999, 42}`):

| Result | Scenario | Alg | Detector | Topology | Latency | BW | SHA-256 (16 hex) | Done | Msgs | Events |
|---|---|---|---|---|---|---:|---|---:|---:|---:|
| PASS | `baseline` | cbba | fixed | full | constant | 0 | `62769f5311580696` | 20 | 5,684 | 90 |
| PASS | `baseline` | greedy | fixed | full | constant | 0 | `77ac4ef4c8bca0f1` | 20 | 4,207 | 65 |
| PASS | `random_packet_loss` | cbba | fixed | full | constant | 0 | `8b96730569e80a32` | 20 | 6,021 | 168 |
| PASS | `bursty_packet_loss` | cbba | adaptive_ewma | full | uniform | 0 | `0ccea494382f487c` | 20 | 8,635 | 1,196 |
| PASS | `bursty_packet_loss` | greedy | phi_accrual | range | heavy_tail | 1 | `92c0557e3e8389f6` | 20 | 5,754 | 804 |
| PASS | `temporary_disconnection` | cbba | consensus | full | normal | 0 | `abdfb28997d81620` | 20 | 7,856 | 545 |
| PASS | `temporary_disconnection` | cbba | classifier | k_nearest | distance | 1 | `541d6ce73214513a` | 20 | 9,326 | 401 |
| PASS | `permanent_failure` | cbba | immediate | ring | constant | 0 | `9ddb10326a7c5592` | 20 | 14,694 | 1,399 |
| PASS | `network_partition` | greedy | fixed | full | constant | 0 | `4c57d5fde8fa2c98` | 20 | 5,864 | 211 |
| PASS | `reconnection` | cbba | phi_accrual | full | uniform | 1 | `8f19503a77cbb5b9` | 20 | 6,751 | 462 |
| PASS | `reconnection` | greedy | consensus | range | heavy_tail | 1 | `d3319fdf898b80b6` | 20 | 9,097 | 590 |

*(Note: table reflects pre-fix Agent 4 audit baseline; post-fix cross-process `PYTHONHASHSEED=1` vs `9999` invariance is enforced automatically by `test_cross_process_pythonhashseed_and_recording_neutrality` in [test_phase2_scientific_correctness.py](file:///home/biswa/Projects/Resilient/tests/integration/test_phase2_scientific_correctness.py).)*

- **`engine.reset()` replay match:** exact state & event equality (`98b1477305c0f18b`, 400 vs 400 events in pre-fix audit).
- **Floating-point caveat:** bit-identical reproducibility is verified within the same host/Python/NumPy build; cross-CPU/libm/NumPy-version bit-parity is unverified (standard IEEE-754 floating point, no fixed-point arithmetic).

---

## 3. Recording Neutrality Matrix

Pre-fix Agent 4 tested **10 modes** per `(scenario, alg)` (`8r, 20t, 180t, seed=42`): `(record_events, record_snapshots, snapshot_interval) ∈ {(F,F,1), (F,T,1), (T,F,1), (T,T,1), (T,T,2), (T,T,5)}` plus `SimulationSessionManager` (`interval={1,2,5}` and `advance_ticks(1)`): **10/10 PASS** (1 unique state/trace/metrics digest per row).

Post-fix regression `test_cross_process_pythonhashseed_and_recording_neutrality` re-verifies `{F,T}² × interval ∈ {1,3}` on `reconnection` (`duration_ticks=61`) including final-tick snapshot inclusion (`eng.trace.snapshots[-1].tick == 60`).

---

## 4. `snapshot_interval` Benchmark (Pre-Fix Baseline)

`10r / 28t / 200t`, `temporary_disconnection`, `120×120` arena, uncontended, 3 runs after 1 warmup:

| Mode | Mean Runtime (min–max) | `save_gzip` Time | Frames | Est. RAM | Raw JSON | `.replay.json.gz` |
|---|---:|---:|---:|---:|---:|---:|
| Bare `SimulationEngine` | `1.3993s` (`1.3592–1.4666s`) | — | 0 | — | — | — |
| `SessionManager interval=1` | `1.7581s` (`1.6685–1.8242s`) | `0.3406s` | 201 | `3336.6 KiB` | `3022.8 KiB` | `68.9 KiB` |
| `SessionManager interval=2` | `1.5037s` (`1.4588–1.5312s`) | `0.1636s` | 101 | `1703.0 KiB` | `1538.4 KiB` | `42.2 KiB` |
| `SessionManager interval=5` | `1.3869s` (`1.2678–1.4500s`) | `0.0692s` | 41 | `722.8 KiB` | `646.6 KiB` | `25.1 KiB` |

`interval=2` remains the default in `create_default_session()` to stay conservative on 8 GB hosts; switching to `interval=1` costs +0.25s (+17%), +26.7 KiB gzipped on disk, and +1.6 MiB estimated RAM per `10r/28t/200t` run.

---

## 5. Replay Fidelity: Before vs After Phase 2 Fixes

| Aspect | Before Phase 2 | After Phase 2 Fix |
|---|---|---|
| `ReplayFrame.new_event_count` (`interval > 1`) | Only counted 1 tick (`25` vs `49` on `T=40, interval=2`) | Tracks `_last_frame_event_idx`; `sum(new_event_count) == len(events)` exactly |
| Event-to-frame tick alignment | Off-by-one (`events` at `0..T-1`, `frame.tick` at post-step `1..T`); no helper | Added `ReplayRecording.events_up_to(frame_tick)` (`<= 0` for init frame, `< frame_tick` for `frame_tick > 0`) |
| `assignment_consistency` | Cumulative mean mid-run, jumped to instantaneous `final_consistency` at end (`0.9598 → 1.0`) | Cumulative mean consistently in `assignment_consistency`; instantaneous stored separately in `assignment_consistency_inst` |
| `max_frames` truncation | Dropped tail frames silently without count; wasted CPU capturing discarded frames; docs claimed "intermediate" | Drops tail frames without calling `capture_replay_frame`, increments `dropped_frame_count`, forces final frame, docs corrected |
| Schema & provenance | No `schema_version`, `metadata`, `trace_summary`, or hash verification (`seed=999999` accepted silently) | `REPLAY_SCHEMA_VERSION = 1` (legacy loads as `0`), `metadata` (`resilient_version`, `python_version`, `git_commit`, `sim_config_hash`), `trace_summary` on completion, `load_gzip(..., verify_hash=True)` rejects tampered `config_hash` |
| Failure detector evidence on `RobotFrame` | Dropped `phi_value` & `evidence_missing` | Preserved `phi_value` and `evidence_missing` (defaulted empty for legacy replays) |
| `SimulationSessionManager.load_replay` | Did not sync `snapshot_interval`/`max_snapshots`; failed load left half-mutated `FAILED` state | Syncs `snapshot_interval`/`max_snapshots` on success; failed load preserves prior engine/replay/status and records `last_error` |
| `SimulationEngine` final snapshot | Omitted `T-1` when `(T-1) % interval != 0` | Forces snapshot on `tick == duration_ticks - 1` |
| `BatchRunner --resume` | `config_hash()` included recording flags (`2` dup rows on toggle); overwrote `manifest.json` | Added `sim_config_hash()` excluding `{record_events, record_snapshots, snapshot_interval}`; merges `manifest.json` with `started_at` + `resume_history` |
| `ExperimentRunner` `save_events=True` | Silently skipped `events.jsonl` when `record_events=False` | Emits warning log and records `sim_config_hash` in `metadata.json` |

---

## 6. Remaining Reproducibility & Fidelity Caveats (Explicit)

1. **Traffic-coupled CRN on channel RNG:** `loss_rng` and `latency_rng` are shared across all hops sequentially. While `task_init` and `robot_init` are strictly identical across algorithms/detectors/policies for a given seed (confirmed in CRN Fairness Probe), differing message volumes (`cbba` 3,539 vs `greedy` 2,790 draws on `random_packet_loss p=0.3`) desynchronize per-hop channel realizations. Per-`(tick, sender, receiver, seq)` stateless hashing would be required for strict hop-level CRN in Phase 3 if desired.
2. **`peak_rss_mb` is process-lifetime high-water mark:** `resource.getrusage(resource.RUSAGE_SELF).ru_maxrss` never decreases inside a sequential `BatchRunner` process; per-trial memory profiling requires subprocess isolation.
3. **Float rounding in `ReplayFrame`:** Positions/velocities rounded to 3dp, battery % to 2dp, progress % to 1dp, uncertainty to 3dp, distances/avg_latency to 2dp, consistency to 4dp.
4. **Omitted replay fields:** Full `PeerAssessment.transition_history` / `evidence` dicts, per-robot `comm_history`/`local_tasks`, raw `Task.progress`/`execution_cost`, and `NetworkStats.sent_by_type`/`delivered_by_type`/`out_of_order_deliveries`/`p95_latency` remain omitted from `ReplayFrame` to bound memory on 8 GB hosts.
5. **Dashboard view alignment:** `ReplayRecording.events_up_to()` is now available; the 6 Streamlit view modules were intentionally **not** modified in Phase 2 (no unnecessary UI churn) and should migrate from `<= frame.tick` to `events_up_to(frame.tick)` in a future UI pass.
6. **Git commit provenance:** `_git_commit_hash()` returns `None` until the repository has an initial approved commit/tag.
7. **`advance_ticks(1)` frame schedule:** Stepping 1 tick at a time forces odd-tick frame captures (preserving interactive step visibility), so frame count can differ from `run_to_completion()` while simulation state/events remain identical.

