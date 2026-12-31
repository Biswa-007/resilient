"""Aggregation utilities turning trial CSVs into summary tables with CIs."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from resilient.evaluation.statistics import summarize

DEFAULT_METRIC_COLUMNS: tuple[str, ...] = (
    "task_completion_rate",
    "mission_completion_time",
    "workload_jain_fairness",
    "workload_jain_fairness_alive",
    "total_work_units",
    "wasted_work_units",
    "work_efficiency",
    "fd_fpr",
    "fd_fdr",
    "fd_fnr",
    "false_failure_declaration_count",
    "detection_delay_mean",
    "recovery_detection_time_mean",
    "duplicate_assignment_events",
    "duplicate_assignment_episodes",
    "duplicate_completion_count",
    "reassignment_count",
    "stale_yield_events",
    "reconciliation_events",
    "reconciliation_active_updates",
    "unique_lease_expirations",
    "assignment_convergence_time",
    "post_heal_convergence_delay",
    "assignment_consistency_mean",
    "assignment_consistency_final",
    "delivery_ratio",
    "reachable_delivery_ratio",
    "channel_delivery_ratio",
    "comm_overhead_msgs_per_task",
    "comm_overhead_bytes_per_task",
    "comm_overhead_radio_msgs_per_task",
    "comm_overhead_radio_bytes_per_task",
    "avg_delivery_latency",
    "post_reconnection_recovery_rate",
)


def aggregate_results(
    df: pd.DataFrame,
    group_by: Sequence[str] = ("scenario", "algorithm", "detector", "bernoulli_loss"),
    metrics: Sequence[str] = DEFAULT_METRIC_COLUMNS,
) -> pd.DataFrame:
    """Group trial rows and compute mean, median, std, and 95% bootstrap/t CIs."""
    valid_groups = [c for c in group_by if c in df.columns]
    valid_metrics = [m for m in metrics if m in df.columns]
    if df.empty or not valid_groups:
        return pd.DataFrame()

    rows: list[dict[str, object]] = []
    for key, sub in df.groupby(valid_groups, dropna=False, sort=True):
        key_tuple = key if isinstance(key, tuple) else (key,)
        row: dict[str, object] = dict(zip(valid_groups, key_tuple, strict=True))
        row["n_trials"] = int(len(sub))
        for m in valid_metrics:
            s = summarize(sub[m].to_numpy(dtype=float))
            row[f"{m}_n"] = s.n
            row[f"{m}_mean"] = s.mean
            row[f"{m}_median"] = s.median
            row[f"{m}_std"] = s.std
            row[f"{m}_ci_low"] = s.ci95_boot_low
            row[f"{m}_ci_high"] = s.ci95_boot_high
        rows.append(row)
    return pd.DataFrame(rows)


def attach_baseline_degradation(df: pd.DataFrame) -> pd.DataFrame:
    """Compute ``mission_degradation`` and ``completion_ratio_vs_baseline`` per matched seed."""
    if df.empty or "scenario" not in df.columns or "task_completion_rate" not in df.columns:
        return df.copy()
    out = df.copy()
    baseline = out[out["scenario"] == "baseline"]
    if baseline.empty:
        out["mission_degradation"] = None
        out["completion_ratio_vs_baseline"] = None
        return out

    key_cols: list[str] = []
    for col in (
        "algorithm",
        "detector",
        "indirect_liveness_mode",
        "never_heard_cap_unreachable",
        "reallocation_policy",
        "topology",
        "bernoulli_loss",
        "num_robots",
        "num_tasks",
        "seed",
    ):
        if col in out.columns:
            key_cols.append(col)
    if not key_cols:
        out["mission_degradation"] = None
        out["completion_ratio_vs_baseline"] = None
        return out
    base_map = baseline.groupby(key_cols, dropna=False)["task_completion_rate"].mean().to_dict()
    degs: list[float | None] = []
    ratios: list[float | None] = []
    for _, row in out.iterrows():
        k = tuple(row[c] for c in key_cols) if len(key_cols) > 1 else row[key_cols[0]]
        b_tcr = base_map.get(k)
        imp = row["task_completion_rate"]
        if b_tcr is None or pd.isna(b_tcr) or pd.isna(imp):
            degs.append(None)
            ratios.append(None)
        else:
            degs.append(float(b_tcr - imp))
            ratios.append(float(imp / b_tcr) if b_tcr > 0.0 else None)
    out["mission_degradation"] = degs
    out["completion_ratio_vs_baseline"] = ratios
    return out

