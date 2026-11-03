"""A10 on the real data (needs data/raw/legacy, not in Git; skipped otherwise).

About 12 review dates across 2016-2026 (first and last reviews, cash/equity switches): each review row is
rebuilt from inputs truncated at its signal date, from inputs with a planted future, and without later
entitlements, and must equal the full ported run. Then every ledger and parking trade and every ledger
valuation is checked against that session's own prices, and future scrambles must leave earlier
ledger and parking rows unchanged.

Run on the owner's PC:  .venv\\Scripts\\python -m pytest -p no:cacheprovider tests/lookahead -m golden -s
(-s prints the membership-timing and stale-mark tables used in docs/A10_LOOKAHEAD.md.)
"""
import numpy as np
import pandas as pd
import pytest

from bam.analytics import lookahead as la
from bam.analytics.parking_studies import ASSETS_2022, EARLY_END
from bam.engine.costs import STOCK_COST_PER_SIDE
from bam.engine.ledger import PriceTables, run_ledger
from bam.engine.parking import ParkingInputs, prepare_prices, simulate

MAX_PICKS = 14
pytestmark = pytest.mark.golden


@pytest.fixture(scope="session")
def signal_inputs():
    from conftest import _need_data
    _need_data()
    return la.load_signal_inputs(data_version="v1")  # compared with ported_signals (v1)


@pytest.fixture(scope="session")
def picks(ported_signals):
    return la.pick_review_dates(ported_signals.signals)


@pytest.fixture(scope="session")
def prices(signal_inputs):
    return PriceTables.from_raw(signal_inputs.raw)


@pytest.fixture(scope="session")
def etf():
    from bam.data import store
    return store.load_etf_prices()


def _full_row(ported_signals, t):
    s, r = ported_signals.signals, ported_signals.rankings
    return s[s.signal_date.eq(t)].iloc[0], r[r.date.eq(t)].reset_index(drop=True)


def _pick(picks, i):
    if i >= len(picks):
        pytest.skip(f"only {len(picks)} review dates picked")
    return picks[i]


# --- signals -------------------------------------------------------------------------------------------

def test_picked_dates_cover_the_period(ported_signals, picks):
    s = ported_signals.signals.set_index("signal_date")
    assert 10 <= len(picks) <= MAX_PICKS
    assert picks[0] == s.index[0] and picks[-1] == s.index[-1]
    assert {s.target.fillna("").loc[t] != "" for t in picks} == {True, False}
    assert len({t.year for t in picks}) >= 8
    print("\nA10 review dates:", [t.strftime("%Y-%m-%d") for t in picks])


@pytest.mark.parametrize("i", range(MAX_PICKS))
def test_truncated_inputs_give_the_same_review(signal_inputs, ported_signals, picks, i):
    t = _pick(picks, i)
    row, rank = la.signal_at(la.truncate_signal_inputs(signal_inputs, t), t)
    want, want_rank = _full_row(ported_signals, t)
    assert la.compare_signal_rows(want, row, want_rank, rank) == []


@pytest.mark.parametrize("i", range(MAX_PICKS))
def test_planted_future_does_not_change_the_review(signal_inputs, ported_signals, picks, i):
    t = _pick(picks, i)
    row, rank = la.signal_at(la.plant_future_signal_inputs(signal_inputs, t, seed=i), t)
    want, want_rank = _full_row(ported_signals, t)
    assert la.compare_signal_rows(want, row, want_rank, rank) == []


@pytest.mark.parametrize("i", [0, 5])
def test_truncated_inputs_all_columns(signal_inputs, ported_signals, picks, i):
    """Truncation without restricting to the members' columns, on two dates."""
    t = _pick(picks, i)
    row, rank = la.signal_at(la.truncate_signal_inputs(signal_inputs, t), t, restrict_to_members=False)
    want, want_rank = _full_row(ported_signals, t)
    assert la.compare_signal_rows(want, row, want_rank, rank) == []


@pytest.mark.parametrize("i", [0, 5])
def test_planted_future_all_columns(signal_inputs, ported_signals, picks, i):
    """Stronger version on two dates: no restriction to the members' columns."""
    t = _pick(picks, i)
    row, rank = la.signal_at(la.plant_future_signal_inputs(signal_inputs, t, seed=100 + i), t, restrict_to_members=False)
    want, want_rank = _full_row(ported_signals, t)
    assert la.compare_signal_rows(want, row, want_rank, rank) == []


@pytest.mark.parametrize("i", range(MAX_PICKS))
def test_later_splits_do_not_change_the_review(signal_inputs, ported_signals, picks, i):
    """Corporate actions: the full history without any entitlement after t gives the same review."""
    t = _pick(picks, i)
    later = signal_inputs.actions[(signal_inputs.actions.date > t) & signal_inputs.actions.share_multiplier.ne(1)]
    print(f"\n{t.date()}: {len(later)} later split/bonus rows removed")
    row, rank = la.signal_at(la.drop_future_actions(signal_inputs, t), t)
    want, want_rank = _full_row(ported_signals, t)
    assert la.compare_signal_rows(want, row, want_rank, rank) == []


def test_entitlement_multipliers_are_finite_and_positive(signal_inputs):
    """A missing multiplier would wipe all earlier history (see test_nan_multiplier_would_wipe_history)."""
    m = signal_inputs.actions.share_multiplier
    assert np.isfinite(m).all() and (m > 0).all()


def test_membership_timing_report(signal_inputs, ported_signals):
    rep = la.membership_timing(signal_inputs.membership, ported_signals.signals)
    assert len(rep) > 10
    print("\nMembership snapshots and the first review using each:\n" + rep.to_string(index=False))


def test_every_execution_is_the_next_session(signal_inputs, ported_signals):
    s = ported_signals.signals
    days = signal_inputs.days
    assert all(days[days.get_loc(a) + 1] == b for a, b in zip(s.signal_date, s.execution_date))


# --- ledger --------------------------------------------------------------------------------------------

def _fill(suffix):
    return "close" if suffix.startswith("_close") else "open"


def test_ledger_trades_on_earlier_reviews_at_that_sessions_price(ported_ledgers, ported_signals, prices):
    bad = {}
    for suffix, (led, _) in ported_ledgers.items():
        for label, r in led.items():
            p = la.ledger_trade_problems(r.trades, ported_signals.signals, prices, _fill(suffix))
            if p:
                bad[f"{label}{suffix}"] = p[:5]
    assert not bad


def test_ledger_valuations_use_that_days_close(ported_ledgers, signal_inputs, prices):
    bad = {}
    for suffix, (led, _) in ported_ledgers.items():
        for label, r in led.items():
            p = la.ledger_valuation_problems(r.daily, r.trades, signal_inputs.actions, prices)
            if p:
                bad[f"{label}{suffix}"] = p[:5]
    assert not bad


@pytest.mark.parametrize("start,fill", [(None, "close"), ("2022-01-01", "open")])
@pytest.mark.parametrize("cut", ["2017-06-30", "2020-03-31", "2023-11-15", "2026-01-15"])
def test_ledger_future_scramble_leaves_the_past_unchanged(ported_ledgers, ported_signals, signal_inputs, prices,
                                                          start, fill, cut):
    from bam.engine.ledger import ledger_suffix
    full = ported_ledgers[ledger_suffix(fill, start)][0]["net"]
    d = pd.Timestamp(cut)
    if start and d < pd.Timestamp(start):
        pytest.skip("cut before the ledger starts")
    syms = list(prices.close.columns)
    other = run_ledger(la.scramble_prices_after(prices, d), la.scramble_signals_after(ported_signals.signals, d, syms),
                       la.plant_future_actions(signal_inputs.actions, d, syms[:50], signal_inputs.days),
                       STOCK_COST_PER_SIDE, fill, start)
    for a, b in [(full.daily, other.daily), (full.trades, other.trades), (full.dividends, other.dividends)]:
        assert la.prefix_differences(a, b, d) == []


# --- parking -------------------------------------------------------------------------------------------

def _bases(ported_ledgers):
    net = lambda s: ported_ledgers[s][0]["net"].daily.set_index("date")  # noqa: E731
    return {("2022", "open"): net("_2022"), ("2022", "close"): net("_close_2022"),
            ("2016-2020", "open"): net("").loc[:EARLY_END], ("2016-2020", "close"): net("_close").loc[:EARLY_END],
            ("2017-2020", "open"): net("_2017").loc[:EARLY_END], ("2017-2020", "close"): net("_close_2017").loc[:EARLY_END]}


COHORT_START = {"2022_full_with_disclosed_fallback": None, "2022_common_metals_and_gilts": "2022-05-02",
                "2024_all_assets_available": "2024-03-18"}


def test_parking_trades_on_switch_sessions_at_that_sessions_price(ported_parking, ported_ledgers, ported_signals, etf):
    bases = _bases(ported_ledgers)
    bad = {}
    t22 = ported_parking["bam_2022_2026_parking"][0]["parking_trades_and_liquidity.csv"]
    for (cohort, fill, choice), t in t22.groupby(["cohort", "fill", "choice"]):
        base = bases[("2022", fill)]
        start = COHORT_START[cohort] or base.index[0]
        p = la.parking_trade_problems(t, base, etf, ported_signals.signals, fill, start)
        if p:
            bad[(cohort, fill, choice)] = p[:5]
    early = ported_parking["bam_2016_2020_parking"][0]["parking_trades.csv"]
    for (period, fill, choice), t in early.groupby(["period", "fill", "choice"]):
        base = bases[(period, fill)]
        p = la.parking_trade_problems(t, base, etf, ported_signals.signals, fill, base.index[0])
        if p:
            bad[(period, fill, choice)] = p[:5]
    assert not bad, bad


def test_parking_stale_marks_report(ported_parking, etf):
    frames = ported_parking["bam_2022_2026_parking"][0]
    d, t = frames["daily_NAV.csv"], frames["parking_trades_and_liquidity.csv"]
    rows = []
    for key, g in t.groupby(["cohort", "fill", "choice"]):
        dd = d[(d.cohort == key[0]) & (d["fill"] == key[1]) & (d.choice == key[2])]
        stale = la.parking_stale_marks(dd, g, etf)
        rows.append({"cohort": key[0], "fill": key[1], "choice": key[2], "stale_marks": len(stale),
                     "assets": ",".join(sorted(set(stale.asset)))})
    rep = pd.DataFrame(rows)
    print("\nParking marks on a carried-forward close (2022-26 study):\n" + rep[rep.stale_marks > 0].to_string(index=False))
    assert len(rep) > 0


@pytest.mark.parametrize("fill", ["open", "close"])
@pytest.mark.parametrize("cut", ["2022-06-30", "2024-03-28", "2025-09-30"])
def test_parking_future_scramble_leaves_the_past_unchanged(ported_ledgers, etf, fill, cut):
    bases = _bases(ported_ledgers)
    names = ("GOLDBEES", "SILVERBEES")
    d = pd.Timestamp(cut)

    def run(e, bo, bc):
        price, first = prepare_prices(e, ASSETS_2022, bo.index, stale_flag=True)
        return simulate(ParkingInputs(bo, bc, price, first), names, bo.index[0], fill, 0.0005)

    bo, bc = bases[("2022", "open")], bases[("2022", "close")]
    bars = etf[etf.symbol.isin(names) & etf.volume.gt(0) & etf.open.gt(0) & etf.close.gt(0)]
    tradable = pd.Index(bars.groupby("date").symbol.nunique().loc[lambda n: n == len(names)].index)
    a = run(etf, bo, bc)
    b = run(la.scramble_etf_after(etf, d), la.scramble_base_after(bo, d, tradable=tradable),
            la.scramble_base_after(bc, d, tradable=tradable))
    assert la.prefix_differences(a[0], b[0], d) == []
    assert la.prefix_differences(a[2], b[2], d) == []
