"""Headless smoke tests for visualization builders, logging, and validation helpers."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from resilient.core.configuration import CoordinationAlgorithm
from resilient.core.simulation import SimulationEngine
from resilient.experiments.scenarios import build_scenario
from resilient.utils.logging import configure_logging, get_logger
from resilient.utils.validation import (
    ValidationError,
    ensure_finite,
    ensure_non_negative,
    ensure_positive,
    ensure_probability,
    ensure_unique_ids,
)
from resilient.visualization.charts import (
    plot_algorithm_comparison_bar,
    plot_metric_vs_loss,
    save_static_summary_figure,
)
from resilient.visualization.network_view import build_network_graph_figure
from resilient.visualization.simulation_view import build_simulation_map_figure


@pytest.mark.unit
def test_validation_and_logging_helpers(tmp_path: Path) -> None:
    assert ensure_finite(1.5, "x") == 1.5
    assert ensure_probability(0.5, "p") == 0.5
    assert ensure_non_negative(0.0, "n") == 0.0
    assert ensure_positive(2.0, "k") == 2.0
    assert ensure_unique_ids(["a", "b"], "id") == ["a", "b"]
    with pytest.raises(ValidationError):
        ensure_finite(float("nan"), "x")
    with pytest.raises(ValidationError):
        ensure_probability(1.2, "p")
    with pytest.raises(ValidationError):
        ensure_unique_ids(["a", "a"], "id")

    log_file = tmp_path / "run.log"
    configure_logging("INFO", json_format=True, log_file=log_file)
    get_logger("test").info("hello", extra={"structured": {"k": 1}})
    assert log_file.exists() and "hello" in log_file.read_text(encoding="utf-8")


@pytest.mark.unit
def test_visualization_builders_headless(tmp_path: Path) -> None:
    cfg = build_scenario("baseline", seed=3, algorithm=CoordinationAlgorithm.CBBA, duration_ticks=30, num_robots=4, num_tasks=8)
    eng = SimulationEngine(cfg)
    eng.run()
    snap = eng.current_snapshot()
    trajs = {rid: eng.robots[rid].state.trajectory for rid in eng.robot_ids}
    fig_map = build_simulation_map_figure(snap, eng.world, trajectories=trajs)
    fig_net = build_network_graph_figure(snap)
    assert len(fig_map.data) > 0
    assert len(fig_net.data) > 0

    df = pd.DataFrame(
        [
            {"scenario": "baseline", "algorithm": "cbba", "bernoulli_loss": 0.0, "task_completion_rate": 0.9},
            {"scenario": "baseline", "algorithm": "greedy", "bernoulli_loss": 0.0, "task_completion_rate": 0.8},
            {"scenario": "random_packet_loss", "algorithm": "cbba", "bernoulli_loss": 0.3, "task_completion_rate": 0.85},
            {"scenario": "random_packet_loss", "algorithm": "greedy", "bernoulli_loss": 0.3, "task_completion_rate": 0.72},
        ]
    )
    assert len(plot_metric_vs_loss(df, "task_completion_rate").data) == 2
    assert len(plot_algorithm_comparison_bar(df, "task_completion_rate").data) == 2
    out_png = tmp_path / "chart.png"
    save_static_summary_figure(df, "task_completion_rate", str(out_png))
    assert out_png.exists() and out_png.stat().st_size > 1000

