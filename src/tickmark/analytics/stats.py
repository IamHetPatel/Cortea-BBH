"""Pure NumPy/SciPy statistical primitives for forensic screening, SPRT stopping, and calibration."""

from __future__ import annotations

import numpy as np
from scipy import stats


def eb_log_mad_pvalues(
    values: np.ndarray,
    strata: np.ndarray | None = None,
    *,
    m0: float = 10.0,
    df: float = 5.0,
    two_sided: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """Peer-Group Log-MAD with Empirical Bayes shrinkage + pooled Student-t empirical null.

    Returns (z_scores, p_values).
    """
    vals = np.asarray(values, dtype=float)
    n = len(vals)
    if n == 0:
        return np.array([], dtype=float), np.array([], dtype=float)

    y = np.sign(vals) * np.log1p(np.abs(vals))
    g_med = float(np.median(y))
    sigma0 = max(float(1.4826 * np.median(np.abs(y - g_med))), 1e-4)

    if strata is None:
        strata_arr = np.zeros(n, dtype=int)
    else:
        strata_arr = np.asarray(strata)

    z_scores = np.zeros(n, dtype=float)
    pvals = np.ones(n, dtype=float)
    for g in np.unique(strata_arr):
        idx = strata_arr == g
        yg = y[idx]
        ng = len(yg)
        med = float(np.median(yg))
        sig_g = float(1.4826 * np.median(np.abs(yg - med)))
        sig_eb = float(np.sqrt((ng * (sig_g**2) + m0 * (sigma0**2)) / (ng + m0)))
        z = (yg - med) / max(sig_eb, 1e-4)
        z_scores[idx] = z
        if two_sided:
            pvals[idx] = 2.0 * stats.t.sf(np.abs(z), df=df)
        else:
            pvals[idx] = stats.t.sf(z, df=df)

    return z_scores, np.clip(pvals, 1e-15, 1.0)


def cauchy_combine(pvals: np.ndarray | list[float], weights: np.ndarray | list[float] | None = None) -> float:
    """4-line Cauchy Combination Test (CCT): valid under arbitrary intra-cluster dependence."""
    p = np.clip(np.asarray(pvals, dtype=float), 1e-15, 1.0 - 1e-15)
    if len(p) == 0:
        return 1.0
    w = np.ones_like(p) / len(p) if weights is None else np.asarray(weights, dtype=float) / np.sum(weights)
    t_stat = float(np.sum(w * np.tan((0.5 - p) * np.pi)))
    return float(np.clip(0.5 - np.arctan(t_stat) / np.pi, 1e-15, 1.0))


def benjamini_hochberg(pvals: np.ndarray | list[float]) -> np.ndarray:
    """Standard Benjamini-Hochberg adjusted q-values."""
    p = np.asarray(pvals, dtype=float)
    m = len(p)
    if m == 0:
        return np.array([], dtype=float)
    order = np.argsort(p)
    ranked = p[order]
    ranks = np.arange(1, m + 1, dtype=float)
    q_ranked = ranked * m / ranks
    q_ranked = np.minimum.accumulate(q_ranked[::-1])[::-1]
    q_ranked = np.clip(q_ranked, 0.0, 1.0)
    q = np.empty(m, dtype=float)
    q[order] = q_ranked
    return q


def stratified_bh_fdr(pvals: np.ndarray | list[float], families: list[str]) -> np.ndarray:
    """Apply Benjamini-Hochberg independently per scheme family."""
    p = np.asarray(pvals, dtype=float)
    q = np.ones_like(p)
    fam_arr = np.asarray(families, dtype=object)
    for fam in np.unique(fam_arr):
        idx = fam_arr == fam
        q[idx] = benjamini_hochberg(p[idx])
    return q


def theil_sen_mk_trend(x: np.ndarray, y: np.ndarray) -> tuple[float, float, float]:
    """Robust Theil-Sen relative slope + Mann-Kendall monotonicity test.

    Returns (relative_total_change, kendall_tau, one_sided_upper_pvalue).
    """
    x_arr = np.asarray(x, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    if len(x_arr) < 5 or np.std(x_arr) == 0 or np.median(y_arr) <= 0:
        return 0.0, 0.0, 1.0
    slope, intercept, _, _ = stats.theilslopes(y_arr, x_arr)
    span = float(np.max(x_arr) - np.min(x_arr))
    base = max(float(intercept + slope * np.min(x_arr)), float(np.median(y_arr[: max(2, len(y_arr) // 3)])), 1e-6)
    rel_change = float((slope * span) / base)
    tau, p_two = stats.kendalltau(x_arr, y_arr)
    if np.isnan(tau) or np.isnan(p_two):
        return 0.0, 0.0, 1.0
    p_upper = float(p_two / 2.0) if tau > 0 else float(1.0 - p_two / 2.0)
    return rel_change, float(tau), float(np.clip(p_upper, 1e-15, 1.0))


def herfindahl_index(counts: np.ndarray | list[int]) -> float:
    c = np.asarray(counts, dtype=float)
    total = float(np.sum(c))
    if total <= 0:
        return 0.0
    shares = c / total
    return float(np.sum(shares**2))


def fisher_cutoff_pvalue(dec_count: int, base_count: int, jan_cn_count: int, base_cn_count: int) -> float:
    """One-sided Fisher exact test for elevated Dec->Jan credit-note reversal rate."""
    table = np.array(
        [
            [max(jan_cn_count, 0), max(dec_count - jan_cn_count, 0)],
            [max(base_cn_count, 0), max(base_count - base_cn_count, 0)],
        ],
        dtype=int,
    )
    if table.sum() == 0 or table[0].sum() == 0 or table[1].sum() == 0:
        return 1.0
    _, p = stats.fisher_exact(table, alternative="greater")
    return float(np.clip(p, 1e-15, 1.0))


def binom_cliff_pvalue(k_cliff: int, n_band: int, expected_prop: float) -> float:
    """One-sided binomial test for excess clustering just below an approval threshold."""
    if n_band < 3 or k_cliff <= 0:
        return 1.0
    p0 = float(np.clip(expected_prop, 1e-4, 0.99))
    res = stats.binomtest(k_cliff, n_band, p0, alternative="greater")
    return float(np.clip(res.pvalue, 1e-15, 1.0))


def sprt_step(prior_logit: float, tier: str, units_spent: int, max_units: int = 3) -> tuple[float, float, str]:
    """4-Tier Forensic Evidence Ladder + Asymmetric Bayes Cutoff (tau=0.78).

    Returns (posterior_prob, posterior_logit, action).
    """
    delta_map = {"A": +5.5, "B": +2.8, "C": +0.3, "D": -5.5}
    delta = delta_map.get(tier.upper(), 0.0)
    post_logit = float(prior_logit + delta)
    post_p = float(1.0 / (1.0 + np.exp(-np.clip(post_logit, -30.0, 30.0))))
    if tier.upper() == "D" or post_p < 0.08:
        return post_p, post_logit, "STOP_CLEAR"
    if tier.upper() == "A" or (tier.upper() == "B" and post_p >= 0.78):
        return post_p, post_logit, "STOP_ACCUSE_READY"
    if units_spent < max_units:
        return post_p, post_logit, "PROBE_NEXT_1U"
    return post_p, post_logit, "PARK_UNRESOLVED"


def poisson_binomial_calibrate(probs: np.ndarray | list[float], target_k: int = 20) -> np.ndarray:
    """12-line exact DP: P(Z_i = 1 | sum_j Z_j = K) for portfolio cardinality calibration."""
    p = np.clip(np.asarray(probs, dtype=float), 1e-6, 1.0 - 1e-6)
    n = len(p)
    if n == 0 or target_k <= 0:
        return p

    def _pmf(arr: np.ndarray) -> np.ndarray:
        dp = np.zeros(len(arr) + 1, dtype=float)
        dp[0] = 1.0
        for pi in arr:
            dp[1:] = dp[1:] * (1.0 - pi) + dp[:-1] * pi
            dp[0] *= 1.0 - pi
        return dp

    full = _pmf(p)
    if target_k >= len(full) or full[target_k] <= 1e-12:
        return p
    cal = np.empty(n, dtype=float)
    for i in range(n):
        loo = _pmf(np.delete(p, i))
        cal[i] = (p[i] * loo[target_k - 1]) / full[target_k]
    return np.clip(cal, 0.0, 1.0)
