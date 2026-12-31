"""Compact, memory-bounded simulation replay recording and serialization layer.

Captures only time-varying telemetry per frame (robots, tasks, network links,
partition state, counters). Static world geometry (bounds, obstacles, zones) is
stored exactly once at the ``ReplayRecording`` level to keep memory low on
8 GB hosts.
"""

from __future__ import annotations

import gzip
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from resilient.core.configuration import SimulationConfig
from resilient.core.events import SimulationEvent
from resilient.core.simulation import SimulationEngine
from resilient.environment.obstacles import Point2D

REPLAY_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class RobotFrame:
    robot_id: str
    x: float
    y: float
    vx: float
    vy: float
    state: str
    battery_pct: float
    active_task_id: str | None
    assigned_tasks: tuple[str, ...]
    completed_count: int
    last_hb_rx: dict[str, int]
    known_neighbors: tuple[str, ...]
    suspicion_states: dict[str, str]
    suspicion_uncertainty: dict[str, float]
    suspicion_reasons: dict[str, str]
    stale_yields: int
    phi_value: dict[str, float | None] = field(default_factory=dict)
    evidence_missing: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class TaskFrame:
    task_id: str
    x: float
    y: float
    priority: float
    state: str
    owner_id: str | None
    completed_by: str | None
    progress_pct: float
    epoch: int
    deadline: int | None
    required_capabilities: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NetworkFrame:
    active_edges: tuple[tuple[str, str, float], ...]
    lost_partition_edges: tuple[tuple[str, str], ...]
    connected_components: tuple[tuple[str, ...], ...]
    partition_active: bool
    isolated_robots: tuple[str, ...]
    total_sent: int
    total_delivered: int
    lost_channel: int
    lost_partition: int
    lost_bandwidth: int
    lost_range: int
    lost_ttl: int
    avg_latency: float | None


@dataclass(frozen=True, slots=True)
class ReplayFrame:
    """Single point-in-time frame in a recorded simulation replay."""

    tick: int
    robots: tuple[RobotFrame, ...]
    tasks: tuple[TaskFrame, ...]
    network: NetworkFrame
    completed_count: int
    expired_count: int
    failed_robot_count: int
    isolated_robot_count: int
    duplicate_assignment_now: int
    assignment_consistency: float | None
    new_event_count: int = 0
    assignment_consistency_inst: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "robots": [asdict(r) for r in self.robots],
            "tasks": [asdict(t) for t in self.tasks],
            "network": asdict(self.network),
            "completed_count": self.completed_count,
            "expired_count": self.expired_count,
            "failed_robot_count": self.failed_robot_count,
            "isolated_robot_count": self.isolated_robot_count,
            "duplicate_assignment_now": self.duplicate_assignment_now,
            "assignment_consistency": self.assignment_consistency,
            "assignment_consistency_inst": self.assignment_consistency_inst,
            "new_event_count": self.new_event_count,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ReplayFrame:
        robots = tuple(
            RobotFrame(
                robot_id=str(r["robot_id"]),
                x=float(r["x"]),
                y=float(r["y"]),
                vx=float(r["vx"]),
                vy=float(r["vy"]),
                state=str(r["state"]),
                battery_pct=float(r["battery_pct"]),
                active_task_id=r.get("active_task_id"),
                assigned_tasks=tuple(str(x) for x in r.get("assigned_tasks", ())),
                completed_count=int(r.get("completed_count", 0)),
                last_hb_rx={str(k): int(v) for k, v in r.get("last_hb_rx", {}).items()},
                known_neighbors=tuple(str(x) for x in r.get("known_neighbors", ())),
                suspicion_states={str(k): str(v) for k, v in r.get("suspicion_states", {}).items()},
                suspicion_uncertainty={str(k): float(v) for k, v in r.get("suspicion_uncertainty", {}).items()},
                suspicion_reasons={str(k): str(v) for k, v in r.get("suspicion_reasons", {}).items()},
                stale_yields=int(r.get("stale_yields", 0)),
                phi_value={
                    str(k): (float(v) if v is not None else None)
                    for k, v in r.get("phi_value", {}).items()
                },
                evidence_missing={
                    str(k): tuple(str(x) for x in v)
                    for k, v in r.get("evidence_missing", {}).items()
                },
            )
            for r in raw.get("robots", [])
        )
        tasks = tuple(
            TaskFrame(
                task_id=str(t["task_id"]),
                x=float(t["x"]),
                y=float(t["y"]),
                priority=float(t["priority"]),
                state=str(t["state"]),
                owner_id=t.get("owner_id"),
                completed_by=t.get("completed_by"),
                progress_pct=float(t["progress_pct"]),
                epoch=int(t["epoch"]),
                deadline=t.get("deadline"),
                required_capabilities=tuple(str(c) for c in t.get("required_capabilities", ())),
            )
            for t in raw.get("tasks", [])
        )
        n = raw["network"]
        net = NetworkFrame(
            active_edges=tuple((str(e[0]), str(e[1]), float(e[2])) for e in n.get("active_edges", ())),
            lost_partition_edges=tuple((str(e[0]), str(e[1])) for e in n.get("lost_partition_edges", ())),
            connected_components=tuple(tuple(str(x) for x in c) for c in n.get("connected_components", ())),
            partition_active=bool(n.get("partition_active", False)),
            isolated_robots=tuple(str(x) for x in n.get("isolated_robots", ())),
            total_sent=int(n.get("total_sent", 0)),
            total_delivered=int(n.get("total_delivered", 0)),
            lost_channel=int(n.get("lost_channel", 0)),
            lost_partition=int(n.get("lost_partition", 0)),
            lost_bandwidth=int(n.get("lost_bandwidth", 0)),
            lost_range=int(n.get("lost_range", 0)),
            lost_ttl=int(n.get("lost_ttl", 0)),
            avg_latency=float(n["avg_latency"]) if n.get("avg_latency") is not None else None,
        )
        return cls(
            tick=int(raw["tick"]),
            robots=robots,
            tasks=tasks,
            network=net,
            completed_count=int(raw["completed_count"]),
            expired_count=int(raw["expired_count"]),
            failed_robot_count=int(raw["failed_robot_count"]),
            isolated_robot_count=int(raw["isolated_robot_count"]),
            duplicate_assignment_now=int(raw["duplicate_assignment_now"]),
            assignment_consistency=(
                float(raw["assignment_consistency"])
                if raw.get("assignment_consistency") is not None
                else None
            ),
            assignment_consistency_inst=(
                float(raw["assignment_consistency_inst"])
                if raw.get("assignment_consistency_inst") is not None
                else None
            ),
            new_event_count=int(raw.get("new_event_count", 0)),
        )


def capture_replay_frame(
    engine: SimulationEngine,
    *,
    prev_event_count: int = 0,
) -> ReplayFrame:
    """Capture a compact immutable ``ReplayFrame`` from the live ``SimulationEngine``."""
    failed_ids = {rid for rid, r in engine.robots.items() if r.is_failed()}
    isolated_set = set(engine.network.partitions.isolated_robots)
    alive_ids = [rid for rid in engine.robot_ids if rid not in failed_ids]

    robot_frames: list[RobotFrame] = []
    claimants: dict[str, int] = {}
    for rid in engine.robot_ids:
        r = engine.robots[rid]
        st = r.state
        fm = r.failure_monitor
        if rid not in failed_ids and st.active_task_id and st.active_task_id in engine.task_manager:
            gt = engine.task_manager.get(st.active_task_id)
            if not gt.is_terminal:
                claimants[st.active_task_id] = claimants.get(st.active_task_id, 0) + 1
        fresh_window = max(engine.config.failure_detection.heartbeat_interval * 3, engine.config.failure_detection.suspect_timeout)
        known_nbrs = tuple(
            sorted(
                pid
                for pid, a in fm.assessments.items()
                if a.last_heard_tick is not None and engine.current_tick - a.last_heard_tick <= fresh_window
            )
        )
        robot_frames.append(
            RobotFrame(
                robot_id=rid,
                x=round(r.position[0], 3),
                y=round(r.position[1], 3),
                vx=round(st.velocity[0], 3),
                vy=round(st.velocity[1], 3),
                state=r.operational_state.value,
                battery_pct=round(r.battery.fraction * 100.0, 2),
                active_task_id=st.active_task_id,
                assigned_tasks=tuple(st.assigned_tasks),
                completed_count=len(st.completed_tasks),
                last_hb_rx=dict(st.last_heartbeat_timestamps),
                known_neighbors=known_nbrs,
                suspicion_states={pid: a.state.value for pid, a in fm.assessments.items()},
                suspicion_uncertainty={pid: round(a.uncertainty, 3) for pid, a in fm.assessments.items()},
                suspicion_reasons={pid: a.reason for pid, a in fm.assessments.items()},
                stale_yields=st.stale_yields,
                phi_value={
                    pid: (round(a.phi_value, 4) if a.phi_value is not None else None)
                    for pid, a in fm.assessments.items()
                },
                evidence_missing={
                    pid: tuple(a.evidence_missing)
                    for pid, a in fm.assessments.items()
                    if a.evidence_missing
                },
            )
        )

    task_frames = tuple(
        TaskFrame(
            task_id=t.task_id,
            x=round(t.position[0], 3),
            y=round(t.position[1], 3),
            priority=t.priority,
            state=t.state.value,
            owner_id=t.owner_id,
            completed_by=t.completed_by,
            progress_pct=round(t.progress_fraction * 100.0, 1),
            epoch=t.epoch,
            deadline=t.deadline,
            required_capabilities=tuple(sorted(t.required_capabilities)),
        )
        for t in engine.task_manager.all_tasks()
    )

    active_edges = tuple(
        (u, v, round(d, 2)) for u, v, d in engine.network.active_edges()
    )
    # Identify alive robot pairs explicitly severed by partition or isolation
    lost_part_edges: list[tuple[str, str]] = []
    if engine.network.partitions.partition_active or isolated_set:
        for i, u in enumerate(alive_ids):
            for v in alive_ids[i + 1 :]:
                if not engine.network.partitions.can_communicate(u, v):
                    lost_part_edges.append((u, v))

    ns = engine.network.stats
    net_frame = NetworkFrame(
        active_edges=active_edges,
        lost_partition_edges=tuple(lost_part_edges),
        connected_components=tuple(tuple(c) for c in engine.network.connected_components()),
        partition_active=engine.network.partitions.partition_active,
        isolated_robots=tuple(sorted(isolated_set)),
        total_sent=ns.total_sent,
        total_delivered=ns.total_delivered,
        lost_channel=ns.lost_channel,
        lost_partition=ns.lost_partition,
        lost_bandwidth=ns.lost_bandwidth,
        lost_range=ns.lost_range,
        lost_ttl=ns.lost_ttl,
        avg_latency=round(ns.avg_latency, 2) if ns.avg_latency is not None else None,
    )

    cur_cons = (
        engine.trace.consistency_sum / engine.trace.consistency_samples
        if engine.trace.consistency_samples > 0
        else None
    )
    inst_cons = engine._compute_assignment_consistency(frozenset(failed_ids))

    return ReplayFrame(
        tick=engine.current_tick,
        robots=tuple(robot_frames),
        tasks=task_frames,
        network=net_frame,
        completed_count=len(engine.task_manager.completed_tasks()),
        expired_count=len(engine.task_manager.expired_tasks()),
        failed_robot_count=len(failed_ids),
        isolated_robot_count=len(isolated_set & set(alive_ids)),
        duplicate_assignment_now=sum(1 for c in claimants.values() if c > 1),
        assignment_consistency=round(cur_cons, 4) if cur_cons is not None else None,
        assignment_consistency_inst=round(inst_cons, 4) if inst_cons is not None else None,
        new_event_count=max(0, len(engine.event_log) - prev_event_count),
    )


@dataclass(slots=True)
class ReplayRecording:
    """Self-contained replay bundle storing static world once + compact frame sequence."""

    config_dict: dict[str, Any]
    world_dict: dict[str, Any]
    config_hash: str
    seed: int
    snapshot_interval: int
    max_frames: int
    frames: list[ReplayFrame] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False
    dropped_frame_count: int = 0
    schema_version: int = REPLAY_SCHEMA_VERSION
    metadata: dict[str, Any] = field(default_factory=dict)
    trace_summary: dict[str, Any] = field(default_factory=dict)
    source_label: str = "live"

    def append(self, frame: ReplayFrame, *, force: bool = False) -> bool:
        """Append frame respecting ``max_frames`` bound (always keeps final frame on ``force``)."""
        if self.frames and self.frames[-1].tick == frame.tick:
            self.frames[-1] = frame
            return True
        if len(self.frames) >= self.max_frames:
            self.truncated = True
            self.dropped_frame_count += 1
            if force:
                self.frames[-1] = frame
                return True
            return False
        self.frames.append(frame)
        return True

    def events_up_to(self, frame_tick: int) -> list[dict[str, Any]]:
        """Return events causally reflected in ``frame_tick``.

        ``ReplayFrame.tick`` records ``engine.current_tick`` post-step (``1..T``),
        whereas events emitted during step ``t`` carry ``ev["tick"] == t``.
        The initial frame (``frame_tick == 0``) includes ``tick == 0`` (``SIM_START``).
        """
        if frame_tick <= 0:
            return [ev for ev in self.events if int(ev.get("tick", 0)) <= 0]
        return [ev for ev in self.events if int(ev.get("tick", 0)) < frame_tick]

    def frame_at_index(self, idx: int) -> ReplayFrame | None:
        if not self.frames:
            return None
        return self.frames[max(0, min(len(self.frames) - 1, idx))]

    def trajectory_until(self, tick: int, *, tail: int = 80) -> dict[str, list[Point2D]]:
        """Build per-robot trajectories up to ``tick`` from recorded frames."""
        out: dict[str, list[Point2D]] = {}
        for f in self.frames:
            if f.tick > tick:
                break
            for r in f.robots:
                pts = out.setdefault(r.robot_id, [])
                if not pts or abs(pts[-1][0] - r.x) > 1e-3 or abs(pts[-1][1] - r.y) > 1e-3:
                    pts.append((r.x, r.y))
        if tail > 0:
            return {rid: pts[-tail:] for rid, pts in out.items()}
        return out

    def estimated_memory_bytes(self) -> int:
        """Rough in-process byte estimate for diagnostics."""
        if not self.frames:
            return 0
        sample = self.frames[0]
        per_frame = (
            sys.getsizeof(sample)
            + len(sample.robots) * 512
            + len(sample.tasks) * 256
            + len(sample.network.active_edges) * 96
        )
        return per_frame * len(self.frames) + len(self.events) * 192

    def save_gzip(self, path: Path) -> Path:
        """Serialize replay bundle cleanly as gzipped JSON."""
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": self.schema_version,
            "metadata": self.metadata,
            "trace_summary": self.trace_summary,
            "config_dict": self.config_dict,
            "world_dict": self.world_dict,
            "config_hash": self.config_hash,
            "seed": self.seed,
            "snapshot_interval": self.snapshot_interval,
            "max_frames": self.max_frames,
            "truncated": self.truncated,
            "dropped_frame_count": self.dropped_frame_count,
            "frames": [f.to_dict() for f in self.frames],
            "events": self.events,
        }
        with gzip.open(path, "wt", encoding="utf-8") as gz:
            json.dump(payload, gz, separators=(",", ":"))
        return path

    @classmethod
    def load_gzip(cls, path: Path, *, verify_hash: bool = True) -> ReplayRecording:
        with gzip.open(path, "rt", encoding="utf-8") as gz:
            raw = json.load(gz)
        cfg_dict = dict(raw["config_dict"])
        stored_hash = str(raw["config_hash"])
        if verify_hash:
            computed = SimulationConfig.model_validate(cfg_dict).config_hash()
            if computed != stored_hash:
                raise ValueError(
                    f"Replay config_hash mismatch in {path.name}: stored={stored_hash}, computed={computed}"
                )
        rec = cls(
            config_dict=cfg_dict,
            world_dict=dict(raw["world_dict"]),
            config_hash=stored_hash,
            seed=int(raw["seed"]),
            snapshot_interval=int(raw.get("snapshot_interval", 1)),
            max_frames=int(raw.get("max_frames", 1000)),
            truncated=bool(raw.get("truncated", False)),
            dropped_frame_count=int(raw.get("dropped_frame_count", 0)),
            schema_version=int(raw.get("schema_version", 0)),
            metadata=dict(raw.get("metadata", {})),
            trace_summary=dict(raw.get("trace_summary", {})),
            source_label=f"file:{path.name}",
            events=list(raw.get("events", [])),
        )
        rec.frames = [ReplayFrame.from_dict(f) for f in raw.get("frames", [])]
        return rec


def events_to_dicts(events: tuple[SimulationEvent, ...] | list[SimulationEvent]) -> list[dict[str, Any]]:
    return [e.to_dict() for e in events]


def config_from_recording(rec: ReplayRecording) -> SimulationConfig:
    return SimulationConfig.model_validate(rec.config_dict)

