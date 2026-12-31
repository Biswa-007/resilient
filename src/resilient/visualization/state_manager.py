"""Decoupled simulation session state management for the RESILIENT V2 dashboard.

Separates execution, lifecycle status, snapshot recording, playback cursor, and
error handling cleanly from Streamlit rendering. No simulation logic is
duplicated here — every tick delegates directly to ``SimulationEngine``.
"""

from __future__ import annotations

import platform
import resource
import time
import traceback
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from resilient import __version__
from resilient.core.configuration import SimulationConfig
from resilient.core.simulation import SimulationEngine
from resilient.evaluation.metrics import compute_run_metrics
from resilient.experiments.runner import _git_commit_hash
from resilient.experiments.scenarios import build_scenario
from resilient.visualization.replay import (
    ReplayFrame,
    ReplayRecording,
    capture_replay_frame,
    events_to_dicts,
)


class SimulationStatus(StrEnum):
    """Explicit lifecycle states distinguishing READY from COMPLETED."""

    READY = "READY"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


@dataclass(slots=True)
class SimulationSessionManager:
    """Owns one active ``SimulationEngine`` (or loaded replay) and playback cursor."""

    config: SimulationConfig
    snapshot_interval: int = 2
    max_snapshots: int = 600
    status: SimulationStatus = SimulationStatus.READY
    data_source: str = "live"
    playback_index: int = 0
    playback_playing: bool = False
    playback_speed: int = 2
    ticks_per_live_step: int = 5
    selected_robot_id: str | None = None
    last_error: str | None = None
    last_traceback: str | None = None
    cumulative_runtime_s: float = 0.0
    engine: SimulationEngine | None = None
    replay: ReplayRecording = field(init=False)
    _last_event_idx: int = 0
    _last_frame_event_idx: int = 0

    def __post_init__(self) -> None:
        if self.engine is None:
            self._init_live_engine(self.config)

    def _init_live_engine(self, config: SimulationConfig) -> None:
        try:
            cfg = config.model_copy(deep=True)
            cfg.record_snapshots = False  # ReplayRecording manages compact frames instead
            self.config = cfg
            self.engine = SimulationEngine(cfg)
            self.status = SimulationStatus.READY
            self.data_source = "live"
            self.cumulative_runtime_s = 0.0
            self.last_error = None
            self.last_traceback = None
            self._last_event_idx = 0
            self._last_frame_event_idx = 0
            self.replay = ReplayRecording(
                config_dict=cfg.model_dump(mode="json"),
                world_dict=self.engine.world.to_dict(),
                config_hash=cfg.config_hash(),
                seed=cfg.seed,
                snapshot_interval=max(1, self.snapshot_interval),
                max_frames=max(10, self.max_snapshots),
                metadata={
                    "resilient_version": __version__,
                    "python_version": platform.python_version(),
                    "git_commit": _git_commit_hash(),
                    "sim_config_hash": cfg.sim_config_hash(),
                },
                source_label="live",
            )
            init_frame = capture_replay_frame(self.engine, prev_event_count=0)
            self.replay.append(init_frame, force=True)
            self.replay.events = events_to_dicts(self.engine.event_log.events)
            self._last_event_idx = len(self.engine.event_log)
            self._last_frame_event_idx = len(self.engine.event_log)
            self.playback_index = 0
            self.playback_playing = False
            if self.engine.robot_ids and self.selected_robot_id not in self.engine.robot_ids:
                self.selected_robot_id = self.engine.robot_ids[0]
        except Exception as exc:
            self.status = SimulationStatus.FAILED
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_traceback = traceback.format_exc()

    def configure(
        self,
        config: SimulationConfig,
        *,
        snapshot_interval: int | None = None,
        max_snapshots: int | None = None,
    ) -> None:
        if snapshot_interval is not None:
            self.snapshot_interval = max(1, int(snapshot_interval))
        if max_snapshots is not None:
            self.max_snapshots = max(10, int(max_snapshots))
        self._init_live_engine(config)

    def reset(self) -> None:
        self._init_live_engine(self.config)

    def start(self) -> None:
        if self.data_source != "live" or self.engine is None:
            return
        if self.status in {SimulationStatus.READY, SimulationStatus.PAUSED}:
            self.status = SimulationStatus.RUNNING
            self.playback_playing = False

    def pause(self) -> None:
        if self.status == SimulationStatus.RUNNING:
            self.status = SimulationStatus.PAUSED
        self.playback_playing = False

    def resume(self) -> None:
        if self.data_source == "live" and self.engine is not None and not self.engine.finished:
            self.status = SimulationStatus.RUNNING
            self.playback_playing = False

    def advance_ticks(self, count: int = 1, *, force_capture: bool = True) -> int:
        """Advance live engine by ``count`` ticks, recording snapshots at ``snapshot_interval``."""
        if self.data_source != "live" or self.engine is None or self.status == SimulationStatus.FAILED:
            return 0
        if self.engine.finished:
            self.status = SimulationStatus.COMPLETED
            return 0

        steps = 0
        t0 = time.perf_counter()
        try:
            for _ in range(max(1, int(count))):
                more = self.engine.step()
                steps += 1
                is_interval = (self.engine.current_tick % self.snapshot_interval) == 0
                should_capture = (not more) or is_interval or (force_capture and count == 1)
                if should_capture:
                    if not more or len(self.replay.frames) < self.replay.max_frames:
                        frame = capture_replay_frame(
                            self.engine, prev_event_count=self._last_frame_event_idx
                        )
                        self.replay.append(frame, force=not more)
                        self._last_frame_event_idx = len(self.engine.event_log)
                    else:
                        self.replay.truncated = True
                        self.replay.dropped_frame_count += 1
                if not more:
                    self.status = SimulationStatus.COMPLETED
                    break
            self.playback_index = max(0, len(self.replay.frames) - 1)
            if self.engine.finished:
                self.status = SimulationStatus.COMPLETED
                self.replay.trace_summary = compute_run_metrics(
                    self.engine,
                    wall_time_seconds=round(
                        self.cumulative_runtime_s + (time.perf_counter() - t0), 4
                    ),
                )
            elif self.status == SimulationStatus.READY and steps > 0:
                self.status = SimulationStatus.PAUSED
        except Exception as exc:
            self.status = SimulationStatus.FAILED
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_traceback = traceback.format_exc()
        finally:
            self._sync_events()
            self.cumulative_runtime_s += time.perf_counter() - t0
        return steps

    def run_to_completion(self, *, max_ticks: int | None = None) -> int:
        """Run the active live simulation all the way to horizon completion."""
        if self.data_source != "live" or self.engine is None or self.status == SimulationStatus.FAILED:
            return 0
        if self.engine.finished:
            self.status = SimulationStatus.COMPLETED
            return 0

        remaining = self.engine.config.duration_ticks - self.engine.current_tick
        if max_ticks is not None:
            remaining = min(remaining, max_ticks)
        self.status = SimulationStatus.RUNNING
        self.playback_playing = False
        steps = self.advance_ticks(max(1, remaining), force_capture=False)
        if self.engine.finished:
            self.status = SimulationStatus.COMPLETED
        elif self.status != SimulationStatus.FAILED:
            self.status = SimulationStatus.PAUSED
        return steps

    def _sync_events(self) -> None:
        if self.engine is None:
            return
        all_evs = self.engine.event_log.events
        if len(all_evs) > self._last_event_idx:
            new_slice = all_evs[self._last_event_idx :]
            self.replay.events.extend(events_to_dicts(new_slice))
            self._last_event_idx = len(all_evs)

    # Playback controls (operate on recorded frames without mutating live engine)
    def seek(self, frame_idx: int) -> None:
        if self.replay.frames:
            self.playback_index = max(0, min(len(self.replay.frames) - 1, int(frame_idx)))

    def step_playback_forward(self, delta: int = 1) -> None:
        self.playback_playing = False
        self.seek(self.playback_index + delta)

    def step_playback_backward(self, delta: int = 1) -> None:
        self.playback_playing = False
        self.seek(self.playback_index - delta)

    def jump_to_start(self) -> None:
        self.playback_playing = False
        self.seek(0)

    def jump_to_end(self) -> None:
        self.playback_playing = False
        self.seek(len(self.replay.frames) - 1)

    def current_frame(self) -> ReplayFrame | None:
        return self.replay.frame_at_index(self.playback_index)

    def latest_frame(self) -> ReplayFrame | None:
        return self.replay.frame_at_index(len(self.replay.frames) - 1)

    def save_replay(self, path: Path) -> Path:
        return self.replay.save_gzip(path)

    def load_replay(self, path: Path) -> None:
        try:
            rec = ReplayRecording.load_gzip(path)
            cfg = SimulationConfig.model_validate(rec.config_dict)
            self.replay = rec
            self.config = cfg
            self.snapshot_interval = rec.snapshot_interval
            self.max_snapshots = rec.max_frames
            self.engine = None
            self.data_source = rec.source_label
            self.status = SimulationStatus.COMPLETED if rec.frames else SimulationStatus.FAILED
            self.playback_index = 0
            self.playback_playing = False
            self.last_error = None
            self.last_traceback = None
            if rec.frames and rec.frames[0].robots:
                self.selected_robot_id = rec.frames[0].robots[0].robot_id
        except Exception as exc:
            if self.engine is None and not self.replay.frames:
                self.status = SimulationStatus.FAILED
            self.last_error = f"Failed to load replay {path.name}: {type(exc).__name__}: {exc}"
            self.last_traceback = traceback.format_exc()

    def live_metrics(self) -> dict[str, Any] | None:
        """Compute exact metrics from the live engine, or ``None`` in file-replay mode."""
        if self.engine is None:
            return None
        return compute_run_metrics(
            self.engine,
            wall_time_seconds=round(self.cumulative_runtime_s, 4),
            peak_rss_mb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2),
        )

    def process_rss_mb(self) -> float:
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)

    def current_tick(self) -> int:
        f = self.current_frame()
        if f is not None:
            return f.tick
        if self.engine is not None:
            return self.engine.current_tick
        return 0

    def is_live(self) -> bool:
        return self.data_source == "live" and self.engine is not None


def create_default_session() -> SimulationSessionManager:
    cfg = build_scenario("temporary_disconnection", seed=42, duration_ticks=300, num_robots=10, num_tasks=28)
    cfg.world.width = 120.0
    cfg.world.height = 120.0
    cfg.tasks.cost_min = 12.0
    cfg.tasks.cost_max = 24.0
    return SimulationSessionManager(config=cfg, snapshot_interval=2, max_snapshots=400)

