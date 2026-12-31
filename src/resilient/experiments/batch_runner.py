"""Sequential batch experiment executor exporting incremental CSV rows."""

from __future__ import annotations

import csv
import json
import platform
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from resilient import __version__
from resilient.core.configuration import SimulationConfig
from resilient.experiments.runner import ExperimentRunner
from resilient.utils.logging import get_logger

logger = get_logger("experiments.batch")


class BatchRunner:
    """Runs experiment configurations strictly sequentially to bound memory on 8 GB hosts."""

    def __init__(self, *, save_trial_artifacts: bool = False, save_events: bool = False) -> None:
        self.save_trial_artifacts = save_trial_artifacts
        self.save_events = save_events
        self._runner = ExperimentRunner()

    def run_batch(
        self,
        configs: Sequence[SimulationConfig],
        output_dir: Path,
        *,
        resume: bool = False,
    ) -> Path:
        """Execute ``configs`` sequentially and stream each result row to ``results.csv``."""
        output_dir.mkdir(parents=True, exist_ok=True)
        csv_path = output_dir / "results.csv"
        manifest_path = output_dir / "manifest.json"

        completed_keys: set[tuple[str, int, str]] = set()
        existing_header: list[str] | None = None
        prior_manifest: dict[str, Any] | None = None
        if resume and manifest_path.exists():
            try:
                prior_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                prior_manifest = None
        if resume and csv_path.exists():
            with csv_path.open("r", encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                existing_header = list(reader.fieldnames or [])
                for row in reader:
                    completed_keys.add(
                        (
                            row.get("scenario", ""),
                            int(row.get("seed", -1)),
                            row.get("sim_config_hash") or row.get("config_hash", ""),
                        )
                    )

        sim_hashes = [c.sim_config_hash() for c in configs]
        manifest: dict[str, Any] = {
            "started_at": (
                prior_manifest.get("started_at", datetime.now(tz=UTC).isoformat())
                if prior_manifest is not None
                else datetime.now(tz=UTC).isoformat()
            ),
            "resumed_at": datetime.now(tz=UTC).isoformat() if prior_manifest is not None else None,
            "resilient_version": __version__,
            "python_version": platform.python_version(),
            "total_configs": len(configs),
            "save_trial_artifacts": self.save_trial_artifacts,
            "save_events": self.save_events,
            "config_hashes": [c.config_hash() for c in configs],
            "sim_config_hashes": sim_hashes,
        }
        if prior_manifest is not None:
            prev_runs = list(prior_manifest.get("resume_history", []))
            prev_runs.append(
                {
                    "resumed_at": manifest["resumed_at"],
                    "previous_total_configs": prior_manifest.get("total_configs"),
                }
            )
            manifest["resume_history"] = prev_runs
            merged_hashes = list(dict.fromkeys(list(prior_manifest.get("config_hashes", [])) + manifest["config_hashes"]))
            merged_sim_hashes = list(
                dict.fromkeys(list(prior_manifest.get("sim_config_hashes", [])) + sim_hashes)
            )
            manifest["config_hashes"] = merged_hashes
            manifest["sim_config_hashes"] = merged_sim_hashes
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        fieldnames = existing_header
        write_mode = "a" if (resume and csv_path.exists() and existing_header) else "w"
        with csv_path.open(write_mode, encoding="utf-8", newline="") as f:
            writer: csv.DictWriter[str] | None = (
                csv.DictWriter(f, fieldnames=fieldnames) if (write_mode == "a" and fieldnames) else None
            )
            for idx, cfg in enumerate(configs):
                key = (cfg.scenario_name, cfg.seed, cfg.sim_config_hash())
                legacy_key = (cfg.scenario_name, cfg.seed, cfg.config_hash())
                if resume and (key in completed_keys or legacy_key in completed_keys):
                    logger.info("Skipping completed trial %d/%d: %s seed=%d", idx + 1, len(configs), cfg.scenario_name, cfg.seed)
                    continue
                trial_dir = (
                    output_dir / "trials" / f"{idx:04d}_{cfg.scenario_name}_{cfg.coordination.algorithm.value}_s{cfg.seed}"
                    if self.save_trial_artifacts
                    else None
                )
                result_row: dict[str, Any] = self._runner.run_single(
                    cfg,
                    output_dir=trial_dir,
                    save_events=self.save_events,
                    save_config=self.save_trial_artifacts,
                )
                if writer is None:
                    fieldnames = list(result_row.keys())
                    writer = csv.DictWriter(f, fieldnames=fieldnames)
                    writer.writeheader()
                writer.writerow(result_row)
                f.flush()
                logger.info(
                    "Trial %d/%d complete: scenario=%s alg=%s det=%s seed=%d tcr=%.3f time=%.2fs",
                    idx + 1,
                    len(configs),
                    cfg.scenario_name,
                    cfg.coordination.algorithm.value,
                    cfg.failure_detection.detector.value,
                    cfg.seed,
                    float(result_row["task_completion_rate"] or 0.0),
                    float(result_row["wall_time_seconds"] or 0.0),
                )

        manifest["completed_at"] = datetime.now(tz=UTC).isoformat()
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return csv_path

