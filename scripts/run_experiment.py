#!/usr/bin/env python3
"""CLI to execute sequential batch experiments across scenarios, algorithms, detectors, and seeds."""

from __future__ import annotations

import argparse
from pathlib import Path

from resilient.core.configuration import SimulationConfig
from resilient.experiments.batch_runner import BatchRunner
from resilient.experiments.scenarios import SCENARIO_NAMES, build_scenario
from resilient.experiments.seeds import SeedManager
from resilient.utils.logging import configure_logging


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run a sequential batch of RESILIENT experiments.")
    p.add_argument(
        "--scenarios",
        nargs="+",
        default=["baseline", "random_packet_loss", "bursty_packet_loss", "temporary_disconnection", "permanent_failure", "network_partition", "reconnection"],
        help=f"Scenario names ({', '.join(SCENARIO_NAMES)}).",
    )
    p.add_argument("--algorithms", nargs="+", default=["cbba", "greedy"], choices=["cbba", "greedy"])
    p.add_argument(
        "--detectors",
        nargs="+",
        default=["fixed"],
        choices=["immediate", "fixed", "adaptive_ewma", "phi_accrual", "consensus", "classifier"],
    )
    p.add_argument("--loss-sweep", nargs="+", type=float, default=[0.0, 0.2, 0.5])
    p.add_argument("--seeds", type=int, default=3, help="Number of deterministic seeds starting at --seed-start.")
    p.add_argument("--seed-start", type=int, default=0)
    p.add_argument("--robots", type=int, default=10)
    p.add_argument("--tasks", type=int, default=30)
    p.add_argument("--ticks", type=int, default=1000)
    p.add_argument("--output-dir", type=Path, default=Path("experiments/results/latest"))
    p.add_argument("--save-artifacts", action="store_true")
    p.add_argument("--save-events", action="store_true")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--log-level", type=str, default="INFO")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    configure_logging(args.log_level)
    seeds = SeedManager.seed_range(args.seed_start, args.seeds)
    configs: list[SimulationConfig] = []

    for scen in args.scenarios:
        for alg in args.algorithms:
            for det in args.detectors:
                if scen.lower() in {"b", "random_packet_loss"}:
                    for p in args.loss_sweep:
                        for s in seeds:
                            cfg = build_scenario(
                                scen,
                                seed=s,
                                algorithm=alg,
                                detector=det,
                                duration_ticks=args.ticks,
                                num_robots=args.robots,
                                num_tasks=args.tasks,
                                packet_loss=p,
                            )
                            cfg.record_events = args.save_events
                            configs.append(cfg)
                else:
                    for s in seeds:
                        cfg = build_scenario(
                            scen,
                            seed=s,
                            algorithm=alg,
                            detector=det,
                            duration_ticks=args.ticks,
                            num_robots=args.robots,
                            num_tasks=args.tasks,
                        )
                        cfg.record_events = args.save_events
                        configs.append(cfg)

    runner = BatchRunner(
        save_trial_artifacts=args.save_artifacts,
        save_events=args.save_events,
    )
    csv_path = runner.run_batch(configs, args.output_dir, resume=args.resume)
    print(f"Batch complete ({len(configs)} trials). Results written to: {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

