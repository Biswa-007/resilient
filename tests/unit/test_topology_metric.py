"""Regression tests ensuring topology is exported and stratified in evaluation outputs."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from resilient.core.simulation import SimulationEngine
from resilient.evaluation.aggregation import attach_baseline_degradation
from resilient.evaluation.metrics import compute_run_metrics
from resilient.evaluation.reports import generate_report
from resilient.experiments.scenarios import build_scenario


@pytest.mark.unit
@pytest.mark.parametrize("topo", ["full", "range", "k_nearest", "ring"])
def test_compute_run_metrics_exports_topology_fields(topo: str) -> None:
    cfg = build_scenario("baseline", seed=0, duration_ticks=5, num_robots=4, num_tasks=4)
    cfg.communication.topology = topo  # type: ignore[assignment]
    cfg.communication.comm_range = 45.0
    cfg.communication.k_neighbors = 2
    eng = SimulationEngine(cfg)
    eng.run()
    m = compute_run_metrics(eng)
    assert m["topology"] == topo
    assert m["comm_range"] == pytest.approx(45.0)
    assert m["k_neighbors"] == 2


@pytest.mark.unit
def test_aggregation_and_reports_stratify_by_topology(tmp_path: Path) -> None:
    rows = []
    for seed, (full_cbba, full_greedy, rng_cbba, rng_greedy) in enumerate(
        [(1.0, 0.9, 0.7, 0.8), (0.95, 0.85, 0.65, 0.75), (0.98, 0.88, 0.68, 0.78)]
    ):
        for alg, tcr_f, tcr_r in [("cbba", full_cbba, rng_cbba), ("greedy", full_greedy, rng_greedy)]:
            rows.append(
                {
                    "scenario": "baseline",
                    "algorithm": alg,
                    "detector": "fixed",
                    "reallocation_policy": "wait_until_confirmed",
                    "topology": "full",
                    "bernoulli_loss": 0.0,
                    "num_robots": 4,
                    "num_tasks": 8,
                    "seed": seed,
                    "task_completion_rate": tcr_f,
                }
            )
            rows.append(
                {
                    "scenario": "reconnection",
                    "algorithm": alg,
                    "detector": "fixed",
                    "reallocation_policy": "wait_until_confirmed",
                    "topology": "range",
                    "bernoulli_loss": 0.0,
                    "num_robots": 4,
                    "num_tasks": 8,
                    "seed": seed,
                    "task_completion_rate": tcr_r,
                }
            )
            rows.append(
                {
                    "scenario": "baseline",
                    "algorithm": alg,
                    "detector": "fixed",
                    "reallocation_policy": "wait_until_confirmed",
                    "topology": "range",
                    "bernoulli_loss": 0.0,
                    "num_robots": 4,
                    "num_tasks": 8,
                    "seed": seed,
                    "task_completion_rate": tcr_r + 0.05,
                }
            )
    df = pd.DataFrame(rows)
    deg = attach_baseline_degradation(df)
    # reconnection/range MUST match baseline/range (diff == +0.05), NOT baseline/full!
    rec_range = deg[(deg["scenario"] == "reconnection") & (deg["topology"] == "range")]
    assert rec_range["mission_degradation"].to_list() == pytest.approx([0.05] * len(rec_range))

    csv_path = tmp_path / "results.csv"
    df.to_csv(csv_path, index=False)
    md_path, json_path = generate_report(csv_path, tmp_path / "out_alg", compare_col="algorithm", metric="task_completion_rate")
    data = json.loads(json_path.read_text(encoding="utf-8"))
    # baseline has 2 topology strata (full, range) + reconnection has 1 (range) = 3 stratified comparisons
    assert len(data["pairwise_comparisons"]) == 3
    assert {(p["scenario"], p["strata"]["topology"]) for p in data["pairwise_comparisons"]} == {
        ("baseline", "full"),
        ("baseline", "range"),
        ("reconnection", "range"),
    }
    assert "topology" in md_path.read_text(encoding="utf-8")

    _, topo_json = generate_report(csv_path, tmp_path / "out_topo", compare_col="topology", metric="task_completion_rate")
    topo_data = json.loads(topo_json.read_text(encoding="utf-8"))
    assert len(topo_data["pairwise_comparisons"]) == 2
    assert {p["strata"]["algorithm"] for p in topo_data["pairwise_comparisons"]} == {"cbba", "greedy"}
