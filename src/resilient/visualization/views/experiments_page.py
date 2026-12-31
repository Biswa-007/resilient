"""Page 8: Experiment Analytics separating seed-level trials from aggregated statistics."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from resilient.evaluation.aggregation import aggregate_results, attach_baseline_degradation
from resilient.evaluation.statistics import compare_paired, holm_bonferroni
from resilient.visualization.charts import plot_algorithm_comparison_bar, plot_metric_vs_loss
from resilient.visualization.theme import (
    ACCENT_CYAN,
    ACCENT_GREEN,
    render_kpi_strip,
    render_note,
    render_page_header,
)

ANALYTICAL_METRICS = (
    "task_completion_rate",
    "mission_completion_time",
    "fd_fpr",
    "fd_fdr",
    "fd_fnr",
    "false_failure_declaration_count",
    "detection_delay_mean",
    "reassignment_count",
    "duplicate_assignment_events",
    "duplicate_completion_count",
    "comm_overhead_msgs_per_task",
    "assignment_consistency_mean",
)


def _find_csvs(base_dir: Path = Path("experiments/results")) -> list[Path]:
    if not base_dir.exists():
        return []
    return sorted(base_dir.rglob("results.csv"))


def render_experiments_page() -> None:
    render_page_header(
        "Experiments",
        "Load batch results CSVs, filter cohorts, separate seed-level trials from aggregated CIs & hypothesis tests",
    )
    csvs = _find_csvs()
    if not csvs:
        render_note("No experiment CSV files found under experiments/results/. Run scripts/run_experiment.py to generate trial data.")
        return

    chosen = st.selectbox("Results Dataset", [str(p) for p in csvs])
    try:
        df_raw = pd.read_csv(chosen)
    except Exception as exc:
        st.error(f"Failed to read {chosen}: {exc}")
        return
    if df_raw.empty:
        render_note("Selected CSV contains zero rows.", warn=True)
        return

    df = attach_baseline_degradation(df_raw)

    # Multi-filter controls
    fc1, fc2, fc3, fc4 = st.columns(4)
    scens = sorted(df["scenario"].dropna().unique().tolist()) if "scenario" in df.columns else []
    algs = sorted(df["algorithm"].dropna().unique().tolist()) if "algorithm" in df.columns else []
    dets = sorted(df["detector"].dropna().unique().tolist()) if "detector" in df.columns else []
    pols = sorted(df["reallocation_policy"].dropna().unique().tolist()) if "reallocation_policy" in df.columns else []

    sel_scens = fc1.multiselect("Scenario", scens, default=scens) if scens else []
    sel_algs = fc2.multiselect("Algorithm", algs, default=algs) if algs else []
    sel_dets = fc3.multiselect("Detector", dets, default=dets) if dets else []
    sel_pols = fc4.multiselect("Policy", pols, default=pols) if pols else []

    filt = df.copy()
    if scens and sel_scens:
        filt = filt[filt["scenario"].isin(sel_scens)]
    if algs and sel_algs:
        filt = filt[filt["algorithm"].isin(sel_algs)]
    if dets and sel_dets:
        filt = filt[filt["detector"].isin(sel_dets)]
    if pols and sel_pols:
        filt = filt[filt["reallocation_policy"].isin(sel_pols)]

    n_seeds = int(filt["seed"].nunique()) if "seed" in filt.columns else 0
    render_kpi_strip(
        [
            ("Filtered Trials", str(len(filt)), f"of {len(df)} total rows", ACCENT_CYAN),
            ("Unique Seeds", str(n_seeds), "matched CRN seeds", ACCENT_GREEN),
            ("Scenarios", str(filt["scenario"].nunique()) if "scenario" in filt.columns else "—", "active cohorts", ACCENT_CYAN),
            ("Algorithms", str(filt["algorithm"].nunique()) if "algorithm" in filt.columns else "—", "compared", ACCENT_CYAN),
            ("Detectors", str(filt["detector"].nunique()) if "detector" in filt.columns else "—", "compared", ACCENT_CYAN),
        ]
    )

    if filt.empty:
        render_note("No rows match the selected filters.", warn=True)
        return

    cmp_candidates = [c for c in ("algorithm", "detector", "reallocation_policy") if c in filt.columns]
    default_idx = next((i for i, c in enumerate(cmp_candidates) if filt[c].nunique(dropna=True) >= 2), 0)
    cc1, cc2 = st.columns(2)
    group_col = cc1.selectbox("Group / Compare by", cmp_candidates, index=default_idx)
    avail_metrics = [m for m in ANALYTICAL_METRICS if m in filt.columns]
    metric = cc2.selectbox("Metric", avail_metrics)

    st.plotly_chart(plot_algorithm_comparison_bar(filt, metric, group_col=group_col), width="stretch")

    if "bernoulli_loss" in filt.columns and filt["bernoulli_loss"].nunique(dropna=True) > 1:
        st.plotly_chart(plot_metric_vs_loss(filt, metric, group_col=group_col), width="stretch")

    tab_agg, tab_stats, tab_raw = st.tabs([
        "Aggregated Statistics (95% Bootstrap CIs)",
        "Paired Hypothesis Tests (Holm-Adjusted)",
        "Individual Seed-Level Trials",
    ])
    with tab_agg:
        render_note("Aggregated cohort summaries (mean, median, std, 95% bootstrap CI). Trial counts n_trials are explicitly listed.")
        g_cols = [c for c in ("scenario", "algorithm", "detector", "reallocation_policy", "bernoulli_loss") if c in filt.columns]
        agg = aggregate_results(filt, group_by=g_cols, metrics=avail_metrics)
        st.dataframe(agg, width="stretch", hide_index=True)

    with tab_stats:
        levels = sorted(filt[group_col].dropna().unique().tolist())
        if len(levels) < 2 or "seed" not in filt.columns:
            render_note("Select a grouping column with at least 2 distinct levels and seed data for paired comparisons.")
        else:
            stat_rows = []
            for scen, sub in filt.groupby("scenario", sort=True):
                piv = sub.pivot_table(index="seed", columns=group_col, values=metric, aggfunc="mean")
                for i in range(len(levels)):
                    for j in range(i + 1, len(levels)):
                        la, lb = levels[i], levels[j]
                        if la in piv.columns and lb in piv.columns:
                            res = compare_paired(piv[la].to_numpy(), piv[lb].to_numpy())
                            stat_rows.append(
                                {
                                    "Scenario": scen,
                                    "A": la,
                                    "B": lb,
                                    "n_pairs": res["n_pairs"],
                                    "Mean (A-B)": round(res["mean_diff"], 4) if res["mean_diff"] is not None else None,
                                    "Test": res["recommended_test"],
                                    "p_raw": res["p_value"],
                                    "Effect": f"{res['effect_size_name']}={res['effect_size']:.3f}" if res["effect_size"] is not None else "—",
                                    "Shapiro p": round(res["shapiro_p"], 4) if res["shapiro_p"] is not None else None,
                                }
                            )
            valid_idx = [i for i, r in enumerate(stat_rows) if r["p_raw"] is not None]
            if valid_idx:
                adj = holm_bonferroni([float(stat_rows[i]["p_raw"]) for i in valid_idx])
                for i, p_adj in zip(valid_idx, adj, strict=True):
                    stat_rows[i]["p_holm"] = p_adj
            if stat_rows:
                st.dataframe(pd.DataFrame(stat_rows), width="stretch", hide_index=True)

    with tab_raw:
        render_note("Individual seed-level trial rows — do NOT confuse single-seed observations with aggregated cohort means.")
        st.dataframe(filt, width="stretch", hide_index=True, height=340)

