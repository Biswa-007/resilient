"""Single-trial experiment runner persisting metadata, config snapshots, metrics, and logs."""

from __future__ import annotations

import gc
import json
import platform
import resource
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from resilient import __version__
from resilient.core.configuration import SimulationConfig
from resilient.core.simulation import SimulationEngine
from resilient.evaluation.metrics import compute_run_metrics
from resilient.utils.logging import get_logger

logger = get_logger("experiments.runner")


def _git_commit_hash() -> str | None:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip() or None
    except Exception:
        return None
    return None


def _current_rss_mb() -> float:
    """Current process max RSS in MiB on Linux (``ru_maxrss`` is in KiB)."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


class ExperimentRunner:
    """Runs one deterministic trial and saves compact artifacts without holding runs in memory."""

    def run_single(
        self,
        config: SimulationConfig,
        *,
        output_dir: Path | None = None,
        save_events: bool = True,
        save_config: bool = True,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        engine = SimulationEngine(config)
        engine.run()
        elapsed = time.perf_counter() - t0
        rss_mb = _current_rss_mb()

        metrics = compute_run_metrics(
            engine,
            wall_time_seconds=round(elapsed, 4),
            peak_rss_mb=round(rss_mb, 2),
        )
        # Flatten dict-valued per-robot counts for CSV compatibility while keeping JSON copy
        tasks_per_robot = metrics.pop("tasks_per_robot")
        metrics["tasks_per_robot_json"] = json.dumps(tasks_per_robot, sort_keys=True)

        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)
            if save_config:
                config.to_yaml(output_dir / "config.yaml")
            if save_events:
                if config.record_events:
                    engine.event_log.write_jsonl(output_dir / "events.jsonl")
                else:
                    logger.warning(
                        "save_events=True requested for scenario=%s seed=%d, but config.record_events=False; skipping events.jsonl",
                        config.scenario_name,
                        config.seed,
                    )
            metadata = {
                "timestamp": datetime.now(tz=UTC).isoformat(),
                "resilient_version": __version__,
                "python_version": platform.python_version(),
                "platform": platform.platform(),
                "git_commit": _git_commit_hash(),
                "config_hash": config.config_hash(),
                "sim_config_hash": config.sim_config_hash(),
                "seed": config.seed,
                "scenario": config.scenario_name,
            }
            (output_dir / "metadata.json").write_text(
                json.dumps(metadata, indent=2), encoding="utf-8"
            )
            (output_dir / "metrics.json").write_text(
                json.dumps({**metrics, "tasks_per_robot": tasks_per_robot}, indent=2),
                encoding="utf-8",
            )

        del engine
        gc.collect()
        return metrics

