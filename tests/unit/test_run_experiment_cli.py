"""Tests for scripts/run_experiment.py Phase 3 CLI flags and backward compatibility."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from pydantic import ValidationError


def _load_run_experiment() -> ModuleType:
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "run_experiment.py"
    spec = importlib.util.spec_from_file_location("run_experiment_cli", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.unit
def test_run_experiment_defaults_preserve_backward_compatibility() -> None:
    mod = _load_run_experiment()
    args = mod.parse_args(
        ["--scenarios", "baseline", "--algorithms", "cbba", "--seeds", "2", "--robots", "4", "--tasks", "8", "--ticks", "50"]
    )
    assert args.policies == ["wait_until_confirmed"]
    assert args.topologies is None
    assert args.comm_range is None
    assert args.cost_min is None
    assert args.cost_max is None
    assert args.deadline_fraction is None
    assert args.deadline_min is None
    assert args.deadline_max is None

    cfgs = mod.build_experiment_configs(args)
    assert len(cfgs) == 2
    assert cfgs[0].communication.topology == "full"
    assert cfgs[0].communication.comm_range == pytest.approx(60.0)
    assert cfgs[0].recovery.reallocation_policy == "wait_until_confirmed"
    assert cfgs[0].tasks.cost_min == pytest.approx(6.0)
    assert cfgs[0].tasks.cost_max == pytest.approx(16.0)
    assert cfgs[0].tasks.deadline_fraction == pytest.approx(0.0)
    assert cfgs[0].record_events is False


@pytest.mark.unit
def test_run_experiment_sweeps_policies_topologies_and_task_overrides() -> None:
    mod = _load_run_experiment()
    args = mod.parse_args(
        [
            "--scenarios",
            "baseline",
            "reconnection",
            "--algorithms",
            "cbba",
            "greedy",
            "--detectors",
            "fixed",
            "--policies",
            "wait_until_confirmed",
            "lease_expiry",
            "--topologies",
            "full",
            "range",
            "k_nearest",
            "--comm-range",
            "45.0",
            "--cost-min",
            "12.0",
            "--cost-max",
            "26.0",
            "--deadline-fraction",
            "0.6",
            "--deadline-min",
            "90",
            "--deadline-max",
            "240",
            "--seeds",
            "2",
            "--seed-start",
            "5",
            "--robots",
            "8",
            "--tasks",
            "28",
            "--ticks",
            "260",
            "--save-events",
        ]
    )
    cfgs = mod.build_experiment_configs(args)
    # 2 scenarios * 2 algs * 1 det * 2 policies * 3 topologies * 2 seeds = 48
    assert len(cfgs) == 48
    assert {c.recovery.reallocation_policy for c in cfgs} == {"wait_until_confirmed", "lease_expiry"}
    assert {c.communication.topology for c in cfgs} == {"full", "range", "k_nearest"}
    assert {c.seed for c in cfgs} == {5, 6}
    for c in cfgs:
        assert c.communication.comm_range == pytest.approx(45.0)
        assert c.tasks.cost_min == pytest.approx(12.0)
        assert c.tasks.cost_max == pytest.approx(26.0)
        assert c.tasks.deadline_fraction == pytest.approx(0.6)
        assert c.tasks.deadline_min == 90
        assert c.tasks.deadline_max == 240
        assert c.record_events is True


@pytest.mark.unit
def test_run_experiment_rejects_invalid_override_values() -> None:
    mod = _load_run_experiment()
    with pytest.raises(ValidationError):
        bad_cost = mod.parse_args(
            ["--scenarios", "baseline", "--algorithms", "cbba", "--seeds", "1", "--cost-min", "30", "--cost-max", "10"]
        )
        mod.build_experiment_configs(bad_cost)

    with pytest.raises(ValidationError):
        bad_dl = mod.parse_args(
            ["--scenarios", "baseline", "--algorithms", "cbba", "--seeds", "1", "--deadline-min", "200", "--deadline-max", "100"]
        )
        mod.build_experiment_configs(bad_dl)

    with pytest.raises(ValidationError):
        bad_frac = mod.parse_args(
            ["--scenarios", "baseline", "--algorithms", "cbba", "--seeds", "1", "--deadline-fraction", "1.5"]
        )
        mod.build_experiment_configs(bad_frac)

    with pytest.raises(ValidationError):
        bad_range = mod.parse_args(
            ["--scenarios", "baseline", "--algorithms", "cbba", "--seeds", "1", "--comm-range", "-5"]
        )
        mod.build_experiment_configs(bad_range)


@pytest.mark.unit
def test_run_experiment_p3a_matrix_size_and_matching() -> None:
    mod = _load_run_experiment()
    args = mod.parse_args(
        [
            "--scenarios",
            "baseline",
            "random_packet_loss",
            "bursty_packet_loss",
            "temporary_disconnection",
            "permanent_failure",
            "reconnection",
            "--algorithms",
            "cbba",
            "greedy",
            "--detectors",
            "fixed",
            "--policies",
            "wait_until_confirmed",
            "--topologies",
            "full",
            "--loss-sweep",
            "0.35",
            "--cost-min",
            "12.0",
            "--cost-max",
            "26.0",
            "--deadline-fraction",
            "0.6",
            "--deadline-min",
            "90",
            "--deadline-max",
            "240",
            "--seeds",
            "20",
            "--seed-start",
            "0",
            "--robots",
            "8",
            "--tasks",
            "28",
            "--ticks",
            "260",
        ]
    )
    cfgs = mod.build_experiment_configs(args)
    assert len(cfgs) == 240
    assert len({c.sim_config_hash() for c in cfgs}) == 240
