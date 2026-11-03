"""A9a: the independent reference formulas (bam.audit.reference) agree with the engine on random data
with gaps. Fast and synthetic; the real-data version is src/bam/audit/a9_formulas.py (results in
docs/AUDIT_A9.md)."""
import numpy as np
import pandas as pd
import pytest

from bam.audit import reference as ref
from bam.signals.alpha import rolling_alpha
from bam.signals.breadth import breadth_tests, rsi_wilder
from bam.signals.momentum import momentum_score
from bam.signals.select import top_n


@pytest.fixture(scope="module")
def market():
    rng = np.random.default_rng(42)
    n = 700
    bench = pd.Series(1000 * np.cumprod(1 + rng.normal(0.0004, 0.01, n)))
    cols = {}
    for i in range(6):
        p = 100 * np.cumprod(1 + rng.normal(0.0005, 0.02, n))
        if i % 2:  # gaps: a short one and a long one
            p[100:103] = np.nan
            p[400:450] = np.nan
        cols[f"S{i}"] = p
    return pd.DataFrame(cols), bench


def test_rsi_matches(market):
    cl, _ = market
    for s in cl:
        a, b = rsi_wilder(cl[s]).to_numpy(), ref.rsi_wilder_series(cl[s].to_numpy())
        assert np.array_equal(np.isnan(a), np.isnan(b))
        assert np.nanmax(np.abs(a - b)) < 1e-9


def test_momentum_and_alpha_match(market):
    cl, bench = market
    mom, alp = momentum_score(cl), rolling_alpha(cl, bench)
    for s in cl:
        c = cl[s].to_numpy()
        for k in range(0, len(c), 7):
            for e, g in ((mom[s].iloc[k], ref.momentum(c, k)), (alp[s].iloc[k], ref.alpha_ols(c, bench.to_numpy(), k))):
                assert np.isnan(e) == np.isnan(g)
                if np.isfinite(e):
                    assert e == pytest.approx(g, rel=1e-8, abs=1e-15)


def test_breadth_tests_and_eligibility_match(market):
    cl, bench = market
    tests, eligible = breadth_tests(cl, bench)
    b = bench.to_numpy()
    for s in cl:
        c, rsi = cl[s].to_numpy(), ref.rsi_wilder_series(cl[s].to_numpy())
        for k in range(len(c)):
            t = ref.breadth_components(c, b, rsi, k)
            assert (t is not None) == bool(eligible[s].iloc[k]), (s, k)
            if t is not None:
                assert sum(t.values()) == tests[s].iloc[k]


def test_top10_ties_match():
    scores = pd.Series({"D": 1.0, "B": 2.0, "A": 2.0, "C": np.nan, "E": 0.5})
    members = sorted(scores.index)
    assert ref.top10(scores.to_dict(), 3) == list(top_n(scores, members, 3).index) == ["A", "B", "D"]
