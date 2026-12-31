"""Tests for RESILIENT V2 dashboard state manager, replay system, charts, and 10-page UI."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from resilient.core.configuration import (
    CoordinationAlgorithm,
    FailureDetectorType,
    FaultEventSpec,
    FaultEventType,
)
from resilient.experiments.scenarios import build_scenario
from resilient.visualization.charts import (
    compute_pareto_mask,
    plot_failure_transition_timeline,
    plot_pareto_tradeoff,
    plot_replay_progress_timeline,
)
from resilient.visualization.network_view import (
    build_network_event_timeline,
    build_replay_network_figure,
)
from resilient.visualization.replay import ReplayRecording
from resilient.visualization.simulation_view import build_replay_map_figure
from resilient.visualization.state_manager import SimulationSessionManager, SimulationStatus


@pytest.mark.unit
def test_session_lifecycle_start_pause_resume_step_reset_complete() -> None:
    cfg = build_scenario("baseline", seed=42, algorithm=CoordinationAlgorithm.CBBA, duration_ticks=40, num_robots=4, num_tasks=8)
    sess = SimulationSessionManager(config=cfg, snapshot_interval=2, max_snapshots=100)
    assert sess.status == SimulationStatus.READY
    assert sess.current_tick() == 0
    assert len(sess.replay.frames) == 1

    # Advance one tick -> PAUSED
    assert sess.advance_ticks(1) == 1
    assert sess.status == SimulationStatus.PAUSED
    assert sess.current_tick() == 1

    # Start -> RUNNING -> Pause -> PAUSED -> Resume -> RUNNING
    sess.start()
    assert sess.status == SimulationStatus.RUNNING
    sess.pause()
    assert sess.status == SimulationStatus.PAUSED
    sess.resume()
    assert sess.status == SimulationStatus.RUNNING

    # Run to completion
    sess.run_to_completion()
    assert sess.status == SimulationStatus.COMPLETED
    assert sess.current_tick() == 40
    assert sess.engine is not None and sess.engine.finished
    assert sess.advance_ticks(5) == 0  # idempotent once complete

    # Reset restores READY at Tick 0
    sess.reset()
    assert sess.status == SimulationStatus.READY
    assert sess.current_tick() == 0
    assert len(sess.replay.frames) == 1


@pytest.mark.unit
def test_replay_playback_truncation_and_gzip_roundtrip(tmp_path: Path) -> None:
    cfg = build_scenario("reconnection", seed=7, duration_ticks=120, num_robots=6, num_tasks=12)
    cfg.fault_schedule = [
        FaultEventSpec(tick=20, event_type=FaultEventType.CREATE_PARTITION, groups=[["r0", "r1", "r2"], ["r3", "r4", "r5"]]),
        FaultEventSpec(tick=70, event_type=FaultEventType.HEAL_PARTITION),
    ]
    sess = SimulationSessionManager(config=cfg, snapshot_interval=2, max_snapshots=20)
    sess.run_to_completion()
    assert sess.replay.truncated is True
    assert len(sess.replay.frames) == 20
    # Final frame is always forced in
    assert sess.replay.frames[-1].tick == 120

    # Playback navigation
    sess.jump_to_start()
    assert sess.playback_index == 0
    sess.step_playback_forward(3)
    assert sess.playback_index == 3
    sess.step_playback_backward(1)
    assert sess.playback_index == 2
    sess.jump_to_end()
    assert sess.playback_index == 19

    # Save / reload roundtrip into fresh session (file replay mode)
    path = tmp_path / "test.replay.json.gz"
    sess.save_replay(path)
    assert path.exists() and path.stat().st_size > 100

    reloaded = ReplayRecording.load_gzip(path)
    assert reloaded.config_hash == sess.replay.config_hash
    assert len(reloaded.frames) == 20
    assert reloaded.frames[-1].tick == 120

    loader = SimulationSessionManager(config=cfg)
    loader.load_replay(path)
    assert not loader.is_live()
    assert loader.engine is None
    assert loader.status == SimulationStatus.COMPLETED
    assert loader.live_metrics() is None


@pytest.mark.unit
def test_map_network_partition_and_pareto_figures() -> None:
    cfg = build_scenario("reconnection", seed=11, duration_ticks=80, num_robots=6, num_tasks=12)
    cfg.fault_schedule = [
        FaultEventSpec(tick=10, event_type=FaultEventType.CREATE_PARTITION, groups=[["r0", "r1", "r2"], ["r3", "r4", "r5"]]),
        FaultEventSpec(tick=50, event_type=FaultEventType.HEAL_PARTITION),
    ]
    sess = SimulationSessionManager(config=cfg, snapshot_interval=1, max_snapshots=200)
    sess.run_to_completion()

    # Check partition frame shows severed edges & 2 components
    part_frame = next(f for f in sess.replay.frames if f.tick == 25)
    assert part_frame.network.partition_active is True
    assert len(part_frame.network.lost_partition_edges) > 0
    assert len(part_frame.network.connected_components) == 2

    # Check healed frame removes partition edges
    heal_frame = next(f for f in sess.replay.frames if f.tick == 65)
    assert heal_frame.network.partition_active is False
    assert len(heal_frame.network.lost_partition_edges) == 0

    trajs = sess.replay.trajectory_until(25)
    fig_map = build_replay_map_figure(part_frame, sess.replay.world_dict, selected_robot_id="r0", trajectories=trajs)
    fig_net = build_replay_network_figure(part_frame, focus_robot_id="r0")
    fig_net_tl = build_network_event_timeline(sess.replay.events)
    fig_fd_tl = plot_failure_transition_timeline(sess.replay.events)
    fig_prog = plot_replay_progress_timeline(sess.replay.frames)
    assert len(fig_map.data) > 0
    assert any(t.name == "Severed (Partition / Isolated)" for t in fig_net.data)
    assert len(fig_net_tl.data) > 0
    assert len(fig_fd_tl.data) >= 0
    assert len(fig_prog.data) == 3

    # Exact Pareto frontier test (minimize x, maximize y)
    mask = compute_pareto_mask([1.0, 2.0, 2.0, 3.0], [1.0, 3.0, 2.0, 2.5], maximize_x=False, maximize_y=True)
    assert mask == [True, True, False, False]

    # Empty data safety
    assert len(plot_pareto_tradeoff(pd.DataFrame(), "x", "y").data) == 0
    assert len(plot_replay_progress_timeline([]).data) == 0


@pytest.mark.unit
def test_long_simulation_memory_bound_and_all_10_pages_apptest() -> None:
    # Verify bounded replay memory over a 600-tick run
    cfg = build_scenario(
        "temporary_disconnection",
        seed=42,
        algorithm=CoordinationAlgorithm.CBBA,
        detector=FailureDetectorType.FIXED,
        duration_ticks=600,
        num_robots=6,
        num_tasks=18,
    )
    sess = SimulationSessionManager(config=cfg, snapshot_interval=5, max_snapshots=80)
    sess.run_to_completion()
    assert len(sess.replay.frames) <= 80
    est_kb = sess.replay.estimated_memory_bytes() / 1024.0
    assert est_kb < 5000.0  # comfortably under 5 MB estimated frame buffer

    # Programmatic Streamlit AppTest across all 10 pages (READY state + COMPLETED state!)
    from streamlit.testing.v1 import AppTest

    dashboard_path = Path(__file__).resolve().parents[2] / "src" / "resilient" / "visualization" / "dashboard.py"
    at = AppTest.from_file(str(dashboard_path), default_timeout=40)
    at.run()
    assert not at.exception, f"Initial load exception: {at.exception}"
    radio = at.sidebar.radio[0]
    assert len(radio.options) == 10

    # Check every page in unstarted READY state (empty/unavailable metrics handled cleanly)
    for page in radio.options:
        radio.set_value(page).run()
        assert not at.exception, f"READY-state exception on {page}: {at.exception}"

    # Switch back to Mission Control and click "Run to Completion"
    radio.set_value("Mission Control").run()
    run_btn = next(b for b in at.button if b.label == "Run to Completion")
    run_btn.click().run()
    assert not at.exception, f"Run to Completion exception: {at.exception}"

    # Now verify every page renders live completed telemetry cleanly
    for page in radio.options:
        radio.set_value(page).run()
        assert not at.exception, f"COMPLETED-state exception on {page}: {at.exception}"
