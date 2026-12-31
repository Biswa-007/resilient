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


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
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
    p.add_argument(
        "--policies",
        nargs="+",
        default=["wait_until_confirmed"],
        choices=["immediate_on_suspect", "wait_until_confirmed", "lease_expiry", "conservative_hold"],
        help="Reallocation policies to sweep (default: wait_until_confirmed).",
    )
    p.add_argument(
        "--topologies",
        nargs="+",
        default=None,
        choices=["full", "range", "k_nearest", "ring"],
        help="Optional communication topologies to sweep (default: scenario default).",
    )
    p.add_argument("--comm-range", type=float, default=None, help="Optional communication range (> 0).")
    p.add_argument("--cost-min", type=float, default=None, help="Optional minimum task execution cost (> 0).")
    p.add_argument("--cost-max", type=float, default=None, help="Optional maximum task execution cost (> 0).")
    p.add_argument(
        "--deadline-fraction",
        type=float,
        default=None,
        help="Optional fraction of tasks given deadlines [0.0, 1.0].",
    )
    p.add_argument("--deadline-min", type=int, default=None, help="Optional minimum deadline tick (>= 1).")
    p.add_argument("--deadline-max", type=int, default=None, help="Optional maximum deadline tick (>= 1).")
    p.add_argument(
        "--indirect-liveness-modes",
        nargs="+",
        default=["none"],
        choices=["none", "indirect_veto", "liveness_gossip"],
        help="Optional indirect liveness modes to sweep (default: none, preserving baseline).",
    )
    p.add_argument(
        "--never-heard-cap-unreachable",
        action="store_true",
        help="Cap never-heard peers at UNREACHABLE instead of CONFIRMED_FAILED.",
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
    return p.parse_args(argv)


def _apply_overrides(
    cfg: SimulationConfig,
    args: argparse.Namespace,
    topology: str | None,
    indirect_mode: str = "none",
) -> SimulationConfig:
    if topology is not None:
        cfg.communication.topology = topology  # type: ignore[assignment]
    if args.comm_range is not None:
        cfg.communication.comm_range = args.comm_range
    if args.cost_min is not None:
        cfg.tasks.cost_min = args.cost_min
    if args.cost_max is not None:
        cfg.tasks.cost_max = args.cost_max
    if args.deadline_fraction is not None:
        cfg.tasks.deadline_fraction = args.deadline_fraction
    if args.deadline_min is not None:
        cfg.tasks.deadline_min = args.deadline_min
    if args.deadline_max is not None:
        cfg.tasks.deadline_max = args.deadline_max
    cfg.failure_detection.indirect_liveness_mode = indirect_mode  # type: ignore[assignment]
    cfg.failure_detection.never_heard_cap_unreachable = bool(args.never_heard_cap_unreachable)
    cfg.record_events = args.save_events
    return SimulationConfig.model_validate(cfg.model_dump())


def build_experiment_configs(args: argparse.Namespace) -> list[SimulationConfig]:
    seeds = SeedManager.seed_range(args.seed_start, args.seeds)
    topologies: list[str | None] = list(args.topologies) if args.topologies is not None else [None]
    configs: list[SimulationConfig] = []

    for scen in args.scenarios:
        for alg in args.algorithms:
            for det in args.detectors:
                for pol in args.policies:
                    for topo in topologies:
                        for ind_mode in args.indirect_liveness_modes:
                            if scen.lower() in {"b", "random_packet_loss"}:
                                for p in args.loss_sweep:
                                    for s in seeds:
                                        cfg = build_scenario(
                                            scen,
                                            seed=s,
                                            algorithm=alg,
                                            detector=det,
                                            reallocation_policy=pol,
                                            duration_ticks=args.ticks,
                                            num_robots=args.robots,
                                            num_tasks=args.tasks,
                                            packet_loss=p,
                                        )
                                        configs.append(_apply_overrides(cfg, args, topo, ind_mode))
                            else:
                                for s in seeds:
                                    cfg = build_scenario(
                                        scen,
                                        seed=s,
                                        algorithm=alg,
                                        detector=det,
                                        reallocation_policy=pol,
                                        duration_ticks=args.ticks,
                                        num_robots=args.robots,
                                        num_tasks=args.tasks,
                                    )
                                    configs.append(_apply_overrides(cfg, args, topo, ind_mode))
    return configs


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging(args.log_level)
    configs = build_experiment_configs(args)

    runner = BatchRunner(
        save_trial_artifacts=args.save_artifacts,
        save_events=args.save_events,
    )
    csv_path = runner.run_batch(configs, args.output_dir, resume=args.resume)
    print(f"Batch complete ({len(configs)} trials). Results written to: {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

