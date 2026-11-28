"""Gate 1 Analytics Tests: stats primitives (EB Log-MAD, CCT, Stratified BH, SPRT, Poisson-Binomial DP)."""

from __future__ import annotations

import numpy as np

from tickmark.analytics.stats import (
    cauchy_combine,
    eb_log_mad_pvalues,
    poisson_binomial_calibrate,
    sprt_step,
    stratified_bh_fdr,
)


def test_eb_log_mad_detects_outlier() -> None:
    vals = np.array([100, 110, 95, 105, 102, 98, 108, 101, 99, 5000.0])
    strata = np.array(["A"] * 10)
    z, p = eb_log_mad_pvalues(vals, strata)
    assert z[-1] > 5.0
    assert p[-1] < 0.005
    assert np.all(p[:-1] > 0.05)


def test_cauchy_combine_and_stratified_bh() -> None:
    p_comb = cauchy_combine([0.001, 0.02, 0.4])
    assert p_comb < 0.005
    q = stratified_bh_fdr([0.001, 0.5, 0.002, 0.8], ["F1", "F1", "F2", "F2"])
    assert q[0] == 0.002
    assert q[2] == 0.004


def test_sprt_and_poisson_binomial_dp() -> None:
    p_a, _, act_a = sprt_step(-1.5, "A", 1)
    assert p_a > 0.95 and act_a == "STOP_ACCUSE_READY"

    p_d, _, act_d = sprt_step(-0.5, "D", 1)
    assert p_d < 0.05 and act_d == "STOP_CLEAR"

    p_c, _, act_c = sprt_step(-1.5, "C", 1, max_units=3)
    assert act_c == "PROBE_NEXT_1U"

    # Conditioning 6 strong culprits + 2 weak ones on K=6 should boost the 6 and shrink the 2
    probs = np.array([0.98, 0.97, 0.96, 0.95, 0.95, 0.94, 0.30, 0.25])
    cal = poisson_binomial_calibrate(probs, target_k=6)
    assert np.all(cal[:6] > 0.95)
    assert np.all(cal[6:] < 0.20)
    assert abs(np.sum(cal) - 6.0) < 1e-6
