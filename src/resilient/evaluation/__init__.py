"""Evaluation subsystem exports."""

from resilient.evaluation.aggregation import (
    DEFAULT_METRIC_COLUMNS,
    aggregate_results,
    attach_baseline_degradation,
)
from resilient.evaluation.metrics import (
    compute_robustness_against_baseline,
    compute_run_metrics,
    jains_fairness_index,
)
from resilient.evaluation.reports import generate_report
from resilient.evaluation.statistics import (
    DescriptiveSummary,
    bootstrap_ci,
    cliffs_delta,
    cohens_dz_paired,
    compare_independent,
    compare_paired,
    hedges_g,
    holm_bonferroni,
    summarize,
)

__all__ = [
    "DEFAULT_METRIC_COLUMNS",
    "DescriptiveSummary",
    "aggregate_results",
    "attach_baseline_degradation",
    "bootstrap_ci",
    "cliffs_delta",
    "cohens_dz_paired",
    "compare_independent",
    "compare_paired",
    "compute_robustness_against_baseline",
    "compute_run_metrics",
    "generate_report",
    "hedges_g",
    "holm_bonferroni",
    "jains_fairness_index",
    "summarize",
]

