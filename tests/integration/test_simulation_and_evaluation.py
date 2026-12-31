"""Integration tests: locality enforcement, baseline missions, metrics, stats, batch runner, reports."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from resilient.core.configuration import (
    CoordinationAlgorithm,
    FailureDetectorType,
    SimulationConfig,
)
from resilient.core.simulation import SimulationEngine
from resilient.core.state import SimulationTrace
from resilient.environment.world import World
from resilient.evaluation.metrics import compute_run_metrics, jains_fairness_index
from resilient.evaluation.reports import generate_report
from resilient.evaluation.statistics import (
    bootstrap_ci,
    cliffs_delta,
    compare_paired,
    hedges_g,
    holm_bonferroni,
    summarize,
)
from resilient.experiments.batch_runner import BatchRunner
from resilient.experiments.scenarios import build_scenario
from resilient.tasks.task_manager import TaskManager


@pytest.mark.integration
def test_strict_agent_locality_no_global_references(small_cbba_config: SimulationConfig) -> None:
    eng = SimulationEngine(small_cbba_config)
    eng.run(max_ticks=20)
    forbidden_types = (SimulationEngine, World, TaskManager)
    for rid, robot in eng.robots.items():
        for attr_name, val in vars(robot).items():
            assert not isinstance(val, forbidden_types), f"{rid}.{attr_name} leaks global {type(val)}"
            if val is not robot:
                assert not isinstance(val, type(robot)), f"{rid}.{attr_name} references sibling RobotAgent"
        # Ensure local tasks are distinct objects from ground-truth TaskManager tasks
        for tid, lt in robot.state.local_tasks.items():
            assert lt is not eng.task_manager.get(tid)


@pytest.mark.integration
@pytest.mark.parametrize("algorithm", [CoordinationAlgorithm.CBBA, CoordinationAlgorithm.GREEDY])
def test_baseline_mission_determinism_and_completion(algorithm: CoordinationAlgorithm) -> None:
    cfg1 = build_scenario("baseline", seed=42, algorithm=algorithm, duration_ticks=500, num_robots=10, num_tasks=30)
    cfg2 = build_scenario("baseline", seed=42, algorithm=algorithm, duration_ticks=500, num_robots=10, num_tasks=30)
    e1 = SimulationEngine(cfg1)
    e2 = SimulationEngine(cfg2)
    e1.run()
    e2.run()
    m1 = compute_run_metrics(e1)
    m2 = compute_run_metrics(e2)
    assert m1["task_completion_rate"] > 0.8
    assert m1["tasks_completed"] == m2["tasks_completed"]
    assert m1["mission_completion_time"] == m2["mission_completion_time"]
    assert m1["total_messages"] == m2["total_messages"]
    assert m1["fd_fp"] == 0
    assert m1["false_failure_declaration_count"] == 0


@pytest.mark.integration
def test_metrics_distinguish_fpr_fdr_fnr_and_count() -> None:
    cfg = build_scenario("baseline", seed=1, duration_ticks=5, num_robots=3, num_tasks=2)
    eng = SimulationEngine(cfg)
    eng.trace = SimulationTrace(fd_tp=10, fd_fp=20, fd_fn=5, fd_tn=180, false_failure_declarations=2)
    m = compute_run_metrics(eng)
    assert m["fd_fpr"] == pytest.approx(20 / 200)  # 0.10
    assert m["fd_fdr"] == pytest.approx(20 / 30)  # 0.6667
    assert m["fd_fnr"] == pytest.approx(5 / 15)  # 0.3333
    assert m["false_failure_declaration_count"] == 2
    assert jains_fairness_index([3, 3, 3]) == pytest.approx(1.0)
    assert jains_fairness_index([4, 0]) == pytest.approx(0.5)


@pytest.mark.integration
def test_statistical_utilities() -> None:
    x = [0.80, 0.82, 0.85, 0.83, 0.84, 0.81, 0.86]
    y = [0.71, 0.70, 0.76, 0.72, 0.71, 0.69, 0.74]
    s = summarize(x)
    assert s.n == 7 and s.mean is not None and s.ci95_t_low < s.mean < s.ci95_t_high
    b1 = bootstrap_ci(x, seed=7)
    b2 = bootstrap_ci(x, seed=7)
    assert b1 == b2
    cmp_res = compare_paired(x, y)
    assert cmp_res["p_value"] < 0.01
    assert cmp_res["recommended_test"] in {"paired_t", "wilcoxon_signed_rank"}
    # Constant paired diffs -> exact Wilcoxon two-sided p = 2 / 2^7 = 0.015625
    const_res = compare_paired([1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6], [0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5])
    assert const_res["recommended_test"] == "wilcoxon_signed_rank"
    assert const_res["p_value"] == pytest.approx(2.0 / 128.0)
    assert hedges_g(x, y) > 1.0
    assert cliffs_delta(x, y) == pytest.approx(1.0)
    adj = holm_bonferroni([0.01, 0.04, 0.2])
    assert adj == pytest.approx([0.03, 0.08, 0.2])


@pytest.mark.integration
def test_batch_runner_resume_and_report_generation(tmp_path: Path) -> None:
    configs = [
        build_scenario("baseline", seed=0, algorithm=CoordinationAlgorithm.CBBA, duration_ticks=120, num_robots=5, num_tasks=10),
        build_scenario("baseline", seed=0, algorithm=CoordinationAlgorithm.GREEDY, duration_ticks=120, num_robots=5, num_tasks=10),
        build_scenario("temporary_disconnection", seed=0, algorithm=CoordinationAlgorithm.CBBA, detector=FailureDetectorType.FIXED, duration_ticks=150, num_robots=5, num_tasks=10),
    ]
    out_dir = tmp_path / "batch"
    runner = BatchRunner(save_trial_artifacts=True, save_events=True)
    csv_path = runner.run_batch(configs, out_dir)
    assert csv_path.exists()
    assert (out_dir / "manifest.json").exists()

    # Resume must skip already completed rows without duplicating
    line_count_before = len(csv_path.read_text(encoding="utf-8").strip().splitlines())
    runner.run_batch(configs, out_dir, resume=True)
    line_count_after = len(csv_path.read_text(encoding="utf-8").strip().splitlines())
    assert line_count_after == line_count_before == 4  # header + 3 trials

    md_path, json_path = generate_report(csv_path, tmp_path / "analysis")
    assert md_path.exists() and "RESILIENT Experiment Evaluation Report" in md_path.read_text(encoding="utf-8")
    assert json_path.exists()
    assert np.isfinite(1.0)

