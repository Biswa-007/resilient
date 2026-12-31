#!/usr/bin/env python3
"""CLI to analyze experiment CSV results and emit summaries, statistics, plots, and report.md."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from resilient.evaluation.reports import generate_report
from resilient.visualization.charts import save_static_summary_figure


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Analyze RESILIENT experiment results.")
    p.add_argument("--results", type=Path, required=True, help="Path to results.csv.")
    p.add_argument("--output-dir", type=Path, default=Path("experiments/analysis/latest"))
    p.add_argument("--compare-col", type=str, default="algorithm")
    p.add_argument("--metric", type=str, default="task_completion_rate")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    md_path, json_path = generate_report(
        args.results,
        args.output_dir,
        compare_col=args.compare_col,
        metric=args.metric,
    )
    df = pd.read_csv(args.results)
    if not df.empty and args.metric in df.columns and args.compare_col in df.columns:
        plot_path = args.output_dir / f"{args.metric}_comparison.png"
        save_static_summary_figure(
            df,
            args.metric,
            str(plot_path),
            group_col=args.compare_col,
        )
        print(f"Saved chart: {plot_path}")
    print(f"Saved report: {md_path}")
    print(f"Saved summary: {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

