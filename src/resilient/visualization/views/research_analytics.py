"""Page 9: Research Analytics — multi-objective trade-offs and Pareto-frontier analysis."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from resilient.visualization.charts import plot_pareto_tradeoff
from resilient.visualization.theme import render_note, render_page_header


def _find_csvs(base_dir: Path = Path("experiments/results")) -> list[Path]:
    if not base_dir.exists():
        return []
    return sorted(base_dir.rglob("results.csv"))


def render_research_analytics() -> None:
    render_page_header(
        "Research Analytics",
        "Multi-objective trade-off scatter plots and non-dominated Pareto frontiers (no single-metric winner claims)",
    )
    csvs = _find_csvs()
    if not csvs:
        render_note("No experiment CSVs available under experiments/results/. Run scripts/run_experiment.py first.")
        return

    chosen = st.selectbox("Dataset for Trade-Off Analysis", [str(p) for p in csvs], key="ra_csv")
    df = pd.read_csv(chosen)
    if df.empty:
        render_note("Selected dataset is empty.", warn=True)
        return

    render_note(
        "Pareto frontier stars highlight non-dominated operating points across the two chosen objectives. "
        "No algorithm or detector is labeled universally 'best' from a single metric — interpret trade-offs alongside trial counts and operating parameters."
    )

    label_candidates = [c for c in ("detector", "algorithm", "reallocation_policy", "scenario") if c in df.columns]
    default_lbl = next((i for i, c in enumerate(label_candidates) if df[c].nunique(dropna=True) >= 2), 0)
    label_col = st.selectbox("Series / Group Color", label_candidates, index=default_lbl)

    # Preset research trade-off views
    col1, col2 = st.columns(2)
    with col1:
        st.plotly_chart(
            plot_pareto_tradeoff(
                df,
                "comm_overhead_msgs_per_task",
                "task_completion_rate",
                label_col=label_col,
                maximize_x=False,
                maximize_y=True,
                x_label="Messages / Task (lower better)",
                y_label="Task Completion Rate (higher better)",
                title="Task Completion vs Communication Overhead",
            ),
            width="stretch",
        )
    with col2:
        st.plotly_chart(
            plot_pareto_tradeoff(
                df,
                "fd_fpr",
                "detection_delay_mean",
                label_col=label_col,
                maximize_x=False,
                maximize_y=False,
                x_label="False Positive Rate (lower better)",
                y_label="Detection Delay (ticks, lower better)",
                title="Detection Delay vs False Positive Rate",
            ),
            width="stretch",
        )

    col3, col4 = st.columns(2)
    with col3:
        st.plotly_chart(
            plot_pareto_tradeoff(
                df,
                "reassignment_count",
                "mission_completion_time",
                label_col=label_col,
                maximize_x=False,
                maximize_y=False,
                x_label="Reassignment Count (lower better)",
                y_label="Mission Completion Time (ticks, lower better)",
                title="Reassignment Frequency vs Mission Completion",
            ),
            width="stretch",
        )
    with col4:
        st.plotly_chart(
            plot_pareto_tradeoff(
                df,
                "delivery_ratio",
                "task_completion_rate",
                label_col=label_col,
                maximize_x=True,
                maximize_y=True,
                x_label="Delivery Ratio (higher better)",
                y_label="Task Completion Rate (higher better)",
                title="Network Reliability vs Mission Performance",
            ),
            width="stretch",
        )

    # Custom axis explorer + scaling runtime if present
    with st.expander("Custom Objective Explorer", expanded=False):
        num_cols = sorted(df.select_dtypes(include="number").columns.tolist())
        if len(num_cols) >= 2:
            xc, yc, mx, my = st.columns([2, 2, 1, 1])
            x_col = xc.selectbox("X axis", num_cols, index=num_cols.index("num_robots") if "num_robots" in num_cols else 0)
            y_col = yc.selectbox("Y axis", num_cols, index=num_cols.index("wall_time_seconds") if "wall_time_seconds" in num_cols else 1)
            max_x = mx.checkbox("Maximize X", value=False)
            max_y = my.checkbox("Maximize Y", value=False)
            st.plotly_chart(
                plot_pareto_tradeoff(
                    df,
                    x_col,
                    y_col,
                    label_col=label_col,
                    maximize_x=max_x,
                    maximize_y=max_y,
                    title=f"Custom: {y_col} vs {x_col}",
                ),
                width="stretch",
            )

