"""Markdown and JSON experiment report generator."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from resilient.evaluation.aggregation import aggregate_results, attach_baseline_degradation
from resilient.evaluation.statistics import compare_paired, holm_bonferroni


def _df_to_markdown(frame: pd.DataFrame) -> str:
    """Dependency-free GitHub-flavored Markdown table formatter."""
    headers = [str(c) for c in frame.columns]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for _, row in frame.iterrows():
        cells: list[str] = []
        for col in frame.columns:
            val = row[col]
            if pd.isna(val):
                cells.append("—")
            elif isinstance(val, float):
                cells.append(f"{val:.4f}")
            else:
                cells.append(str(val))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _sanitize_json_value(val: Any) -> Any:
    """Recursively convert NaN/Infinity floats to ``None`` for strict RFC 8259 JSON."""
    import math

    if isinstance(val, float) and not math.isfinite(val):
        return None
    if isinstance(val, dict):
        return {k: _sanitize_json_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_sanitize_json_value(v) for v in val]
    return val


def generate_report(
    results_csv: Path,
    output_dir: Path,
    *,
    compare_col: str = "algorithm",
    metric: str = "task_completion_rate",
) -> tuple[Path, Path]:
    """Generate ``report.md`` and ``summary.json`` from an experiment ``results.csv``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(results_csv)
    df = attach_baseline_degradation(df)

    group_cols = [
        c
        for c in (
            "scenario",
            "algorithm",
            "detector",
            "indirect_liveness_mode",
            "never_heard_cap_unreachable",
            "reallocation_policy",
            "topology",
            "bernoulli_loss",
            "num_robots",
        )
        if c in df.columns
    ]
    agg = aggregate_results(df, group_by=group_cols)

    pairwise: list[dict[str, Any]] = []
    if compare_col in df.columns and "seed" in df.columns and metric in df.columns and "scenario" in df.columns:
        levels = sorted(df[compare_col].dropna().unique().tolist())
        strata_cols = [
            c
            for c in (
                "algorithm",
                "detector",
                "indirect_liveness_mode",
                "never_heard_cap_unreachable",
                "reallocation_policy",
                "topology",
                "bernoulli_loss",
                "num_robots",
                "num_tasks",
            )
            if c in df.columns and c != compare_col
        ]
        if len(levels) >= 2:
            for scen, ssub in df.groupby("scenario", dropna=False, sort=True):
                strata_iter = (
                    ssub.groupby(strata_cols, dropna=False, sort=True)
                    if strata_cols
                    else [((), ssub)]
                )
                for skey, sub in strata_iter:
                    skey_tuple = skey if isinstance(skey, tuple) else (skey,)
                    strata_dict = (
                        dict(zip(strata_cols, skey_tuple, strict=True)) if strata_cols else {}
                    )
                    piv = sub.pivot_table(index="seed", columns=compare_col, values=metric, aggfunc="mean")
                    for i in range(len(levels)):
                        for j in range(i + 1, len(levels)):
                            la, lb = levels[i], levels[j]
                            if la in piv.columns and lb in piv.columns:
                                res = compare_paired(piv[la].to_numpy(), piv[lb].to_numpy())
                                res["scenario"] = str(scen)
                                res["strata"] = strata_dict
                                res["group_a"] = str(la)
                                res["group_b"] = str(lb)
                                res["metric"] = metric
                                pairwise.append(res)

    # Apply Holm-Bonferroni step-down correction across all reported hypothesis tests
    valid_indices = [idx for idx, item in enumerate(pairwise) if item.get("p_value") is not None]
    if valid_indices:
        raw_ps = [float(pairwise[idx]["p_value"]) for idx in valid_indices]
        adj_ps = holm_bonferroni(raw_ps)
        for idx, adj_p in zip(valid_indices, adj_ps, strict=True):
            pairwise[idx]["p_adjusted_holm"] = adj_p
    for item in pairwise:
        item.setdefault("p_adjusted_holm", None)

    summary_payload: dict[str, Any] = _sanitize_json_value(
        {
            "generated_at": datetime.now(tz=UTC).isoformat(),
            "source_csv": str(results_csv),
            "total_trials": int(len(df)),
            "aggregated_rows": json.loads(agg.to_json(orient="records")) if not agg.empty else [],
            "pairwise_comparisons": pairwise,
        }
    )
    json_path = output_dir / "summary.json"
    json_path.write_text(json.dumps(summary_payload, indent=2, allow_nan=False), encoding="utf-8")

    lines: list[str] = [
        "# RESILIENT Experiment Evaluation Report",
        "",
        f"- Generated: `{summary_payload['generated_at']}`",
        f"- Source: `{results_csv}`",
        f"- Total trials: `{len(df)}`",
        "",
        "> **Methodological Note:** Statistical comparisons check normality before selecting parametric vs non-parametric tests. No algorithmic novelty or superiority claim is made without replicated evidence and multiple-comparison control.",
        "",
        "## Aggregated Metrics",
        "",
    ]
    if not agg.empty:
        compact_cols = [
            c
            for c in (
                "scenario",
                "algorithm",
                "detector",
                "topology",
                "bernoulli_loss",
                "n_trials",
                "task_completion_rate_mean",
                "task_completion_rate_std",
                "fd_fpr_mean",
                "fd_fdr_mean",
                "fd_fnr_mean",
                "false_failure_declaration_count_mean",
                "reassignment_count_mean",
                "duplicate_completion_count_mean",
                "delivery_ratio_mean",
            )
            if c in agg.columns
        ]
        lines.append(_df_to_markdown(agg[compact_cols]))
    else:
        lines.append("_No data available._")

    if pairwise:
        lines.extend(["", f"## Paired Comparisons ({compare_col} on `{metric}`)", ""])
        for p in pairwise:
            lines.append(
                f"- **{p['scenario']}** (`{p['group_a']}` vs `{p['group_b']}`): "
                f"test=`{p['recommended_test']}`, n={p['n_pairs']}, "
                f"mean_diff={p['mean_diff']}, p={p['p_value']}, "
                f"p_holm={p['p_adjusted_holm']}, "
                f"{p['effect_size_name']}={p['effect_size']} "
                f"(Shapiro p={p['shapiro_p']})"
            )

    md_path = output_dir / "report.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return (md_path, json_path)
