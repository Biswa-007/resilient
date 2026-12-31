# Simulation Replay Format and Lifecycle

## 1. Overview

RESILIENT V2 separates snapshot recording and playback from `SimulationEngine` inside [replay.py](file:///home/biswa/Projects/Resilient/src/resilient/visualization/replay.py) so batch experiment runs incur zero replay memory overhead.

## 2. Data Model (Schema Version 1)

- **`ReplayRecording`** (static metadata stored **once** per recording):
  - `schema_version` (`1`; legacy unversioned files load as `0`)
  - `metadata` (`resilient_version`, `python_version`, `git_commit`, `sim_config_hash`)
  - `trace_summary` (populated on live simulation completion)
  - `config_dict`: canonical Pydantic JSON snapshot of `SimulationConfig`
  - `world_dict`: world dimensions, obstacles, and zones
  - `config_hash`, `seed`, `snapshot_interval`, `max_frames`, `truncated`, `dropped_frame_count`, `source_label`
  - `frames: list[ReplayFrame]`
  - `events: list[dict[str, Any]]` (incremental slice copies from `EventLog`; aligned via `events_up_to(frame_tick)`)
- **`ReplayFrame`** (frozen slotted dataclasses, captured every `snapshot_interval` ticks + final tick):
  - `tick` (post-step `engine.current_tick`, `0` initially then `1..T`; events emitted during step `t` carry `tick == t`, so `events_up_to(frame_tick)` filters `ev["tick"] < frame_tick` for `frame_tick > 0`), `completed_count`, `expired_count`, `failed_robot_count`, `isolated_robot_count`, `duplicate_assignment_now`, `assignment_consistency` (cumulative mean), `assignment_consistency_inst` (instantaneous), `new_event_count` (all events accumulated since previous captured frame).
  - `robots: tuple[RobotFrame, ...]` — pose `(x, y)`, velocity `(vx, vy)`, operational state, battery %, active task, queue, completed count, last heartbeat timestamps, known neighbors, suspicion states/uncertainty/reasons, `phi_value`, `evidence_missing`, stale yields.
  - `tasks: tuple[TaskFrame, ...]` — position, priority, state, owner, completed_by, progress %, epoch, deadline, capabilities.
  - `network: NetworkFrame` — active edges, severed partition/isolation pairs (`lost_partition_edges`), connected components, partition flag, isolated nodes, cumulative drop-cause counters, average latency.

## 3. Bounding & Truncation Semantics

- Each recording enforces `max_frames` (default 400 in dashboard default session, 600 in direct manager construction).
- When `len(frames) >= max_frames`, **subsequent tail frames** before the final tick are dropped without calling `capture_replay_frame`, `truncated = True` is set, and `dropped_frame_count` is incremented so the UI displays an explicit warning instead of silently hiding missing frames. The final frame on simulation completion is always written (`force=True`), overwriting the last slot.

## 4. Serialization (`*.replay.json.gz`)

- Saved with `ReplayRecording.save_gzip(path)` (compact UTF-8 JSON wrapped in gzip) and loaded with `ReplayRecording.load_gzip(path, verify_hash=True)` (verifies `config_hash` matches `config_dict`).
- Loading a saved replay puts `SimulationSessionManager` into read-only replay mode (`engine = None`, `data_source = "file:<name>"`, `status = COMPLETED`) and syncs `snapshot_interval` / `max_snapshots` from the loaded recording. Metrics available only from live `SimulationTrace` ground-truth accumulators display `—` explicitly unless saved in `trace_summary`.

## 5. Playback Controls

`SimulationSessionManager` supports:
- Timeline scrubbing (`seek(frame_idx)`)
- Play / pause (`playback_playing`) with speed selector (`1×`, `2×`, `4×`, `8×` frames per rerun)
- Step forward / backward one snapshot
- Jump to start (`0`) / jump to end (`len(frames) - 1`)
- Per-robot trajectory reconstruction (`trajectory_until(tick, tail=80)`) strictly from recorded frames.

