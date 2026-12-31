"""Assumption-checked statistical analysis utilities for repeated simulation trials."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import stats


@dataclass(frozen=True, slots=True)
class DescriptiveSummary:
    n: int
    mean: float | None
    median: float | None
    std: float | None
    ci95_t_low: float | None
    ci95_t_high: float | None
    ci95_boot_low: float | None
    ci95_boot_high: float | None
    p5: float | None
    p25: float | None
    p75: float | None
    p95: float | None
    iqr: float | None

    def to_dict(self) -> dict[str, float | int | None]:
        return {
            "n": self.n,
            "mean": self.mean,
            "median": self.median,
            "std": self.std,
            "ci95_t_low": self.ci95_t_low,
            "ci95_t_high": self.ci95_t_high,
            "ci95_boot_low": self.ci95_boot_low,
            "ci95_boot_high": self.ci95_boot_high,
            "p5": self.p5,
            "p25": self.p25,
            "p75": self.p75,
            "p95": self.p95,
            "iqr": self.iqr,
        }


def _clean_array(values: Any) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    return arr[np.isfinite(arr)]


def bootstrap_ci(
    values: Any,
    *,
    confidence: float = 0.95,
    n_bootstrap: int = 2000,
    seed: int = 12345,
) -> tuple[float | None, float | None]:
    """Deterministic percentile bootstrap CI for the mean."""
    arr = _clean_array(values)
    if len(arr) < 2:
        return (None, None)
    if np.allclose(arr, arr[0]):
        val = float(arr[0])
        return (val, val)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(n_bootstrap, len(arr)))
    means = np.mean(arr[idx], axis=1)
    alpha = (1.0 - confidence) * 0.5
    low = float(np.quantile(means, alpha))
    high = float(np.quantile(means, 1.0 - alpha))
    return (low, high)


def summarize(values: Any, *, seed: int = 12345) -> DescriptiveSummary:
    """Compute descriptive statistics, Student-t CI, bootstrap CI, and percentiles."""
    arr = _clean_array(values)
    n = len(arr)
    if n == 0:
        return DescriptiveSummary(0, None, None, None, None, None, None, None, None, None, None, None, None)

    mean = float(np.mean(arr))
    median = float(np.median(arr))
    std = float(np.std(arr, ddof=1)) if n > 1 else None
    p5, p25, p75, p95 = (float(x) for x in np.percentile(arr, [5, 25, 75, 95]))
    iqr = p75 - p25

    t_low: float | None = None
    t_high: float | None = None
    if n >= 2 and std is not None:
        if std == 0.0:
            t_low, t_high = mean, mean
        else:
            se = std / math.sqrt(n)
            t_crit = float(stats.t.ppf(0.975, df=n - 1))
            t_low = mean - t_crit * se
            t_high = mean + t_crit * se

    b_low, b_high = bootstrap_ci(arr, seed=seed)
    return DescriptiveSummary(
        n=n,
        mean=mean,
        median=median,
        std=std,
        ci95_t_low=t_low,
        ci95_t_high=t_high,
        ci95_boot_low=b_low,
        ci95_boot_high=b_high,
        p5=p5,
        p25=p25,
        p75=p75,
        p95=p95,
        iqr=iqr,
    )


def cohens_dz_paired(a: Any, b: Any) -> float | None:
    """Paired Cohen's ``d_z = mean(a - b) / std(a - b)`` (returns ``None`` if undefined/infinite)."""
    xa = np.asarray(a, dtype=float)
    xb = np.asarray(b, dtype=float)
    if len(xa) != len(xb):
        raise ValueError(f"Paired arrays must have equal length ({len(xa)} != {len(xb)})")
    mask = np.isfinite(xa) & np.isfinite(xb)
    d = xa[mask] - xb[mask]
    if len(d) < 2:
        return None
    sd = float(np.std(d, ddof=1))
    if sd == 0.0:
        return 0.0 if float(np.mean(d)) == 0.0 else None
    return float(np.mean(d) / sd)


def hedges_g(a: Any, b: Any) -> float | None:
    """Small-sample bias-corrected Hedges' g effect size (returns ``None`` if undefined/infinite)."""
    xa = _clean_array(a)
    xb = _clean_array(b)
    n1, n2 = len(xa), len(xb)
    if n1 < 2 or n2 < 2:
        return None
    v1 = float(np.var(xa, ddof=1))
    v2 = float(np.var(xb, ddof=1))
    df = n1 + n2 - 2
    s_pool = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / df)
    if s_pool == 0.0:
        diff = float(np.mean(xa) - np.mean(xb))
        return 0.0 if diff == 0.0 else None
    d = (float(np.mean(xa)) - float(np.mean(xb))) / s_pool
    j = 1.0 - 3.0 / (4.0 * df - 1.0)
    return d * j


def cliffs_delta(a: Any, b: Any) -> float | None:
    """Non-parametric Cliff's delta effect size in ``[-1, 1]``."""
    xa = _clean_array(a)
    xb = _clean_array(b)
    if len(xa) == 0 or len(xb) == 0:
        return None
    gt = 0
    lt = 0
    for x in xa:
        gt += int(np.sum(x > xb))
        lt += int(np.sum(x < xb))
    return float((gt - lt) / (len(xa) * len(xb)))


def compare_paired(a: Any, b: Any, *, alpha: float = 0.05) -> dict[str, Any]:
    """Compare matched-seed trial vectors with Shapiro-Wilk normality check.

    Automatically recommends ``paired_t`` when differences pass normality and
    ``n >= 5``; otherwise recommends ``wilcoxon`` signed-rank test.
    """
    xa = np.asarray(a, dtype=float)
    xb = np.asarray(b, dtype=float)
    if len(xa) != len(xb):
        raise ValueError(f"Paired arrays must have equal length ({len(xa)} != {len(xb)})")
    mask = np.isfinite(xa) & np.isfinite(xb)
    xa, xb = xa[mask], xb[mask]
    diffs = xa - xb
    n = len(diffs)
    out: dict[str, Any] = {
        "n_pairs": n,
        "mean_a": float(np.mean(xa)) if n > 0 else None,
        "mean_b": float(np.mean(xb)) if n > 0 else None,
        "mean_diff": float(np.mean(diffs)) if n > 0 else None,
        "median_diff": float(np.median(diffs)) if n > 0 else None,
        "shapiro_p": None,
        "normality_assumed": False,
        "recommended_test": None,
        "statistic": None,
        "p_value": None,
        "effect_size_name": None,
        "effect_size": None,
        "significant_at_alpha": None,
        "note": "",
    }
    if n < 3:
        out["note"] = "Insufficient paired samples (n < 3) for hypothesis testing."
        return out
    if np.allclose(diffs, 0.0):
        out["recommended_test"] = "none_all_zero_diff"
        out["p_value"] = 1.0
        out["effect_size_name"] = "cohens_dz"
        out["effect_size"] = 0.0
        out["significant_at_alpha"] = False
        out["note"] = "All paired differences are identically zero."
        return out

    shapiro_p: float | None = None
    if not np.allclose(diffs, diffs[0]):
        _, sp = stats.shapiro(diffs)
        shapiro_p = float(sp)
    out["shapiro_p"] = shapiro_p
    normal = shapiro_p is not None and shapiro_p >= alpha and n >= 5
    out["normality_assumed"] = normal

    if normal:
        stat, p_val = stats.ttest_rel(xa, xb)
        out["recommended_test"] = "paired_t"
        out["statistic"] = float(stat)
        out["p_value"] = float(p_val)
        out["effect_size_name"] = "cohens_dz"
        out["effect_size"] = cohens_dz_paired(xa, xb)
    else:
        res = stats.wilcoxon(diffs, zero_method="wilcox")
        out["recommended_test"] = "wilcoxon_signed_rank"
        out["statistic"] = float(res.statistic)
        out["p_value"] = float(res.pvalue)
        # Matched-pairs rank-biserial correlation approximation using non-zero diffs
        nz = diffs[diffs != 0.0]
        if len(nz) > 0:
            ranks = stats.rankdata(np.abs(nz))
            r_pos = float(np.sum(ranks[nz > 0.0]))
            r_neg = float(np.sum(ranks[nz < 0.0]))
            out["effect_size_name"] = "rank_biserial"
            out["effect_size"] = (r_pos - r_neg) / (r_pos + r_neg)
        out["note"] = "Used non-parametric Wilcoxon test because normality of differences was rejected or n < 5."

    out["significant_at_alpha"] = bool(out["p_value"] < alpha)
    return out


def compare_independent(a: Any, b: Any, *, alpha: float = 0.05) -> dict[str, Any]:
    """Compare unpaired samples with Shapiro-Wilk + Levene assumption checks."""
    xa = _clean_array(a)
    xb = _clean_array(b)
    n1, n2 = len(xa), len(xb)
    out: dict[str, Any] = {
        "n_a": n1,
        "n_b": n2,
        "mean_a": float(np.mean(xa)) if n1 > 0 else None,
        "mean_b": float(np.mean(xb)) if n2 > 0 else None,
        "shapiro_p_a": None,
        "shapiro_p_b": None,
        "levene_p": None,
        "recommended_test": None,
        "statistic": None,
        "p_value": None,
        "effect_size_name": None,
        "effect_size": None,
        "significant_at_alpha": None,
        "note": "",
    }
    if n1 < 3 or n2 < 3:
        out["note"] = "Insufficient samples (n < 3) for hypothesis testing."
        return out

    pa: float | None = float(stats.shapiro(xa).pvalue) if not np.allclose(xa, xa[0]) else None
    pb: float | None = float(stats.shapiro(xb).pvalue) if not np.allclose(xb, xb[0]) else None
    if pa is None and pb is None:
        lev_p: float | None = None
    else:
        lev_p_raw = float(stats.levene(xa, xb).pvalue)
        lev_p = lev_p_raw if math.isfinite(lev_p_raw) else None
    out["shapiro_p_a"] = pa
    out["shapiro_p_b"] = pb
    out["levene_p"] = lev_p

    if pa is not None and pb is not None and pa >= alpha and pb >= alpha and n1 >= 5 and n2 >= 5:
        stat, p_val = stats.ttest_ind(xa, xb, equal_var=False)
        out["recommended_test"] = "welch_t"
        out["statistic"] = float(stat)
        out["p_value"] = float(p_val)
        out["effect_size_name"] = "hedges_g"
        out["effect_size"] = hedges_g(xa, xb)
    else:
        res = stats.mannwhitneyu(xa, xb, alternative="two-sided")
        out["recommended_test"] = "mann_whitney_u"
        out["statistic"] = float(res.statistic)
        out["p_value"] = float(res.pvalue)
        out["effect_size_name"] = "cliffs_delta"
        out["effect_size"] = cliffs_delta(xa, xb)
        out["note"] = "Used non-parametric Mann-Whitney U due to normality check or small n."
    out["significant_at_alpha"] = bool(out["p_value"] < alpha)
    return out


def holm_bonferroni(p_values: list[float]) -> list[float]:
    """Step-down Holm-Bonferroni adjustment ignoring non-finite entries cleanly."""
    m_total = len(p_values)
    if m_total == 0:
        return []
    valid = [(idx, p) for idx, p in enumerate(p_values) if math.isfinite(p)]
    adjusted: list[float] = [math.nan] * m_total
    if not valid:
        return adjusted
    m = len(valid)
    indexed = sorted(valid, key=lambda pair: pair[1])
    running_max = 0.0
    for rank, (orig_idx, p) in enumerate(indexed):
        adj = min(1.0, max(0.0, (m - rank) * p))
        running_max = max(running_max, adj)
        adjusted[orig_idx] = running_max
    return adjusted

