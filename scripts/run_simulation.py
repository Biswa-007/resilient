#!/usr/bin/env python3
"""CLI to execute a single RESILIENT simulation run."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from resilient.core.configuration import SimulationConfig
from resilient.experiments.runner import ExperimentRunner
from resilient.experiments.scenarios import SCENARIO_NAMES, build_scenario
from resilient.utils.logging import configure_logging


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run a single RESILIENT simulation.")
    p.add_argument("--config", type=Path, default=None, help="YAML/JSON SimulationConfig file.")
    p.add_argument("--scenario", type=str, default="baseline", choices=list(SCENARIO_NAMES))
    p.add_argument("--algorithm", type=str, default="cbba", choices=["cbba", "greedy"])
    p.add_argument(
        "--detector",
        type=str,
        default="fixed",
        choices=["immediate", "fixed", "adaptive_ewma", "phi_accrual", "consensus", "classifier"],
    )
    p.add_argument(
        "--policy",
        type=str,
        default="wait_until_confirmed",
        choices=["immediate_on_suspect", "wait_until_confirmed", "lease_expiry", "conservative_hold"],
    )
    p.add_argument("--robots", type=int, default=10)
    p.add_argument("--tasks", type=int, default=30)
    p.add_argument("--ticks", type=int, default=1000)
    p.add_argument("--loss", type=float, default=0.0)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--output-dir", type=Path, default=None)
    p.add_argument("--no-events", action="store_true")
    p.add_argument("--log-level", type=str, default="INFO")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    configure_logging(args.log_level)
    if args.config is not None:
        cfg = SimulationConfig.from_file(args.config)
    else:
        cfg = build_scenario(
            args.scenario,
            seed=args.seed,
            algorithm=args.algorithm,
            detector=args.detector,
            duration_ticks=args.ticks,
            num_robots=args.robots,
            num_tasks=args.tasks,
            packet_loss=args.loss,
            reallocation_policy=args.policy,
        )
        cfg.record_events = not args.no_events

    runner = ExperimentRunner()
    metrics = runner.run_single(cfg, output_dir=args.output_dir, save_events=not args.no_events)
    print(json.dumps(metrics, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

