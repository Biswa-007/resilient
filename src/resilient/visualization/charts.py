"""Dark-themed Plotly & static Matplotlib charts plus Pareto-frontier analytics."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from resilient.visualization.replay import ReplayFrame
from resilient.visualization.theme import (
    ACCENT_AMBER,
    ACCENT_CYAN,
    ACCENT_GREEN,
    ACCENT_RED,
    CHART_PALETTE,
    TEXT_PRIMARY,
    apply_dark_plotly_layout,
)

matplotlib.use("Agg")

PALETTE = CHART_PALETTE


def compute_pareto_mask(
    x: Sequence[float],
    y: Sequence[float],
    *,
    maximize_x: bool = False,
    maximize_y: bool = True,
) -> list[bool]:
    """Return boolean mask marking non-dominated Pareto-optimal points."""
    n = len(x)
    if n == 0:
        return []
    xs = [float(v) if maximize_x else -float(v) for v in x]
    ys = [float(v) if maximize_y else -float(v) for v in y]
    mask = [True] * n
    for i in range(n):
        if not (np.isfinite(xs[i]) and np.isfinite(ys[i])):
            mask[i] = False
            continue
        for j in range(n):
            if i == j or not (np.isfinite(xs[j]) and np.isfinite(ys[j])):
                continue
            if xs[j] >= xs[i] and ys[j] >= ys[i] and (xs[j] > xs[i] or ys[j] > ys[i]):
                mask[i] = False
                break
    return mask


def plot_pareto_tradeoff(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    *,
    label_col: str = "algorithm",
    maximize_x: bool = False,
    maximize_y: bool = True,
    x_label: str | None = None,
    y_label: str | None = None,
    title: str | None = None,
    height: int = 410,
) -> go.Figure:
    """Scatter plot highlighting the non-dominated Pareto frontier."""
    fig = go.Figure()
    if df.empty or x_col not in df.columns or y_col not in df.columns:
        apply_dark_plotly_layout(fig, title=title or "Trade-Off Analysis (no data)", height=height)
        return fig

    clean = df.dropna(subset=[x_col, y_col]).copy()
    if clean.empty:
        apply_dark_plotly_layout(fig, title=title or "Trade-Off Analysis (no finite values)", height=height)
        return fig

    groups = sorted(clean[label_col].dropna().unique().tolist()) if label_col in clean.columns else ["all"]
    for idx, grp in enumerate(groups):
        sub = clean[clean[label_col] == grp] if label_col in clean.columns else clean
        fig.add_trace(
            go.Scatter(
                x=sub[x_col],
                y=sub[y_col],
                mode="markers",
                name=str(grp),
                marker={
                    "size": 8,
                    "color": CHART_PALETTE[idx % len(CHART_PALETTE)],
                    "opacity": 0.78,
                    "line": {"width": 0.6, "color": "#0D1114"},
                },
                hovertext=[
                    f"{grp} | scen={row.get('scenario', '—')} | seed={row.get('seed', '—')}<br>"
                    f"{x_col}={row[x_col]:.4f} | {y_col}={row[y_col]:.4f}"
                    for _, row in sub.iterrows()
                ],
                hoverinfo="text",
            )
        )

    # Pareto frontier overlay on group means (avoids noise clutter) or points when few rows
    target_df = clean
    if label_col in clean.columns and len(clean) > 25:
        gcols = [c for c in ("scenario", label_col) if c in clean.columns]
        target_df = clean.groupby(gcols, as_index=False)[[x_col, y_col]].mean()
    mask = compute_pareto_mask(
        target_df[x_col].tolist(),
        target_df[y_col].tolist(),
        maximize_x=maximize_x,
        maximize_y=maximize_y,
    )
    front = target_df[mask].sort_values(x_col)
    if not front.empty:
        fig.add_trace(
            go.Scatter(
                x=front[x_col],
                y=front[y_col],
                mode="lines+markers",
                name="Pareto Frontier (non-dominated)",
                line={"color": ACCENT_GREEN, "width": 2.0, "dash": "dash"},
                marker={"symbol": "star", "size": 11, "color": ACCENT_GREEN, "line": {"width": 0.8, "color": TEXT_PRIMARY}},
            )
        )

    apply_dark_plotly_layout(
        fig,
        title=title or f"{y_col} vs {x_col}",
        height=height,
        x_title=x_label or x_col.replace("_", " ").title(),
        y_title=y_label or y_col.replace("_", " ").title(),
        legend_horizontal=True,
        margin={"l": 56, "r": 20, "t": 44, "b": 78},
    )
    return fig


def plot_replay_progress_timeline(frames: list[ReplayFrame], *, height: int = 240) -> go.Figure:
    """Plot mission progress, failed/isolated robots, and packet loss over recorded ticks."""
    fig = go.Figure()
    if not frames:
        apply_dark_plotly_layout(fig, title="Mission Telemetry Timeline (no frames)", height=height)
        return fig
    ticks = [f.tick for f in frames]
    total_tasks = len(frames[0].tasks) or 1
    pct_done = [100.0 * f.completed_count / total_tasks for f in frames]
    cons = [100.0 * f.assignment_consistency if f.assignment_consistency is not None else None for f in frames]
    delivery = [
        100.0 * f.network.total_delivered / f.network.total_sent
        if f.network.total_sent > 0
        else None
        for f in frames
    ]
    fig.add_trace(
        go.Scatter(x=ticks, y=pct_done, mode="lines", name="Mission %", line={"color": ACCENT_GREEN, "width": 2.0})
    )
    fig.add_trace(
        go.Scatter(x=ticks, y=delivery, mode="lines", name="Delivery %", line={"color": ACCENT_CYAN, "width": 1.6})
    )
    fig.add_trace(
        go.Scatter(x=ticks, y=cons, mode="lines", name="Consistency %", line={"color": ACCENT_AMBER, "width": 1.4, "dash": "dot"})
    )
    apply_dark_plotly_layout(
        fig,
        title="Mission, Delivery & Consistency Telemetry",
        height=height,
        x_title="Tick",
        y_title="%",
        legend_horizontal=True,
        margin={"l": 46, "r": 16, "t": 40, "b": 62},
    )
    fig.update_yaxes(range=[0, 105])
    return fig


def plot_failure_transition_timeline(events: list[dict[str, Any]], *, height: int = 260) -> go.Figure:
    """Plot failure-detector suspicion transitions across ticks."""
    color_map = {
        "HEALTHY": ACCENT_GREEN,
        "RECOVERED": ACCENT_GREEN,
        "SUSPECTED": ACCENT_AMBER,
        "UNREACHABLE": "#A371F7",
        "CONFIRMED_FAILED": ACCENT_RED,
    }
    fig = go.Figure()
    sus = [e for e in events if e.get("event_type") == "SUSPICION_CHANGED"]
    if not sus:
        fig.add_annotation(
            text="No failure suspicion transitions recorded yet.",
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.5,
            showarrow=False,
            font={"color": "#8B98A5", "size": 11},
        )
    else:
        for state in ("HEALTHY", "SUSPECTED", "UNREACHABLE", "CONFIRMED_FAILED", "RECOVERED"):
            pts = [e for e in sus if str(e.get("data", {}).get("new")) == state]
            if not pts:
                continue
            fig.add_trace(
                go.Scatter(
                    x=[int(e["tick"]) for e in pts],
                    y=[str(e.get("entity_id", "")) for e in pts],
                    mode="markers",
                    name=state,
                    marker={"size": 9, "color": color_map[state], "line": {"width": 0.8, "color": "#0D1114"}},
                    hovertext=[
                        f"tick={e['tick']} | observer={e.get('data', {}).get('observer')} → target={e.get('entity_id')}<br>"
                        f"{e.get('data', {}).get('old')} → {state}<br>{e.get('data', {}).get('reason', '')}"
                        for e in pts
                    ],
                    hoverinfo="text",
                )
            )
    apply_dark_plotly_layout(
        fig,
        title="Suspicion State Transitions (Target × Tick)",
        height=height,
        x_title="Tick",
        y_title="Target Robot",
        legend_horizontal=True,
        margin={"l": 60, "r": 18, "t": 40, "b": 66},
    )
    return fig


def plot_metric_vs_loss(
    df: pd.DataFrame,
    metric: str,
    *,
    y_label: str | None = None,
    title: str | None = None,
    group_col: str = "algorithm",
    y_range: tuple[float, float] | None = None,
) -> go.Figure:
    """Line chart with mean ± std error bars across Bernoulli packet-loss values."""
    fig = go.Figure()
    if df.empty or "bernoulli_loss" not in df.columns or metric not in df.columns:
        apply_dark_plotly_layout(fig, title=title or f"{metric} vs Packet Loss (no data)")
        return fig

    groups = sorted(df[group_col].dropna().unique().tolist()) if group_col in df.columns else ["all"]
    for idx, grp in enumerate(groups):
        sub = df[df[group_col] == grp] if group_col in df.columns else df
        agg = sub.groupby("bernoulli_loss")[metric].agg(["mean", "std", "count"]).reset_index().sort_values("bernoulli_loss")
        fig.add_trace(
            go.Scatter(
                x=agg["bernoulli_loss"],
                y=agg["mean"],
                error_y={"type": "data", "array": agg["std"].fillna(0.0), "visible": True},
                mode="lines+markers",
                name=str(grp),
                line={"color": CHART_PALETTE[idx % len(CHART_PALETTE)], "width": 2.1},
                marker={"size": 7},
            )
        )
    apply_dark_plotly_layout(
        fig,
        title=title or f"{metric.replace('_', ' ').title()} vs Packet Loss",
        x_title="Bernoulli Packet Loss Probability (p)",
        y_title=y_label or metric.replace("_", " ").title(),
        legend_horizontal=True,
        margin={"l": 56, "r": 20, "t": 44, "b": 72},
    )
    if y_range is not None:
        fig.update_yaxes(range=list(y_range))
    return fig


def plot_algorithm_comparison_bar(
    df: pd.DataFrame,
    metric: str,
    *,
    group_col: str = "algorithm",
    facet_col: str = "scenario",
    y_label: str | None = None,
    title: str | None = None,
    y_range: tuple[float, float] | None = None,
) -> go.Figure:
    """Grouped bar chart comparing algorithms/detectors across scenarios with std bars."""
    fig = go.Figure()
    if df.empty or metric not in df.columns:
        apply_dark_plotly_layout(fig, title=title or f"{metric} comparison (no data)")
        return fig

    groups = sorted(df[group_col].dropna().unique().tolist()) if group_col in df.columns else ["all"]
    scenarios = sorted(df[facet_col].dropna().unique().tolist()) if facet_col in df.columns else ["all"]
    for idx, grp in enumerate(groups):
        means: list[float] = []
        stds: list[float] = []
        for scen in scenarios:
            sub = df
            if group_col in df.columns:
                sub = sub[sub[group_col] == grp]
            if facet_col in df.columns:
                sub = sub[sub[facet_col] == scen]
            vals = sub[metric].dropna().to_numpy(dtype=float)
            means.append(float(np.mean(vals)) if len(vals) else float("nan"))
            stds.append(float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0)
        fig.add_trace(
            go.Bar(
                name=str(grp),
                x=scenarios,
                y=means,
                error_y={"type": "data", "array": stds, "visible": True, "color": "#8B98A5"},
                marker_color=CHART_PALETTE[idx % len(CHART_PALETTE)],
            )
        )
    fig.update_layout(barmode="group")
    apply_dark_plotly_layout(
        fig,
        title=title or f"{metric.replace('_', ' ').title()} by {facet_col.title()} & {group_col.title()}",
        x_title=facet_col.replace("_", " ").title(),
        y_title=y_label or metric.replace("_", " ").title(),
        legend_horizontal=True,
        margin={"l": 56, "r": 20, "t": 44, "b": 84},
    )
    if y_range is not None:
        fig.update_yaxes(range=list(y_range))
    return fig


def save_static_summary_figure(
    df: pd.DataFrame,
    metric: str,
    output_path: str,
    *,
    group_col: str = "algorithm",
    y_label: str | None = None,
    title: str | None = None,
) -> None:
    """Save a publication-ready static Matplotlib figure (PNG/PDF/SVG)."""
    fig, ax = plt.subplots(figsize=(8.0, 4.5), dpi=150)
    scenarios = sorted(df["scenario"].dropna().unique().tolist()) if "scenario" in df.columns else ["all"]
    groups = sorted(df[group_col].dropna().unique().tolist()) if group_col in df.columns else ["all"]
    x = np.arange(len(scenarios))
    width = 0.78 / max(1, len(groups))
    colors = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9"]

    for idx, grp in enumerate(groups):
        means = []
        errs = []
        for scen in scenarios:
            sub = df[(df["scenario"] == scen) & (df[group_col] == grp)] if group_col in df.columns else df
            vals = sub[metric].dropna().to_numpy(dtype=float)
            means.append(float(np.mean(vals)) if len(vals) else np.nan)
            errs.append(float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0)
        offset = (idx - (len(groups) - 1) * 0.5) * width
        ax.bar(x + offset, means, width=width, yerr=errs, capsize=3, color=colors[idx % len(colors)], label=str(grp))

    ax.set_xticks(x)
    ax.set_xticklabels(scenarios, rotation=20, ha="right")
    ax.set_ylabel(y_label or metric.replace("_", " ").title())
    ax.set_title(title or f"{metric.replace('_', ' ').title()} Comparison")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend(title=group_col.replace("_", " ").title())
    fig.tight_layout()
    fig.savefig(output_path)
    plt.close(fig)
