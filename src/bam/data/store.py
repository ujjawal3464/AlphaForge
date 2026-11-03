"""Load the research inputs from AlphaForge's copy of the legacy data (``data/raw/legacy/``).

Read-only: nothing here writes to ``data/raw/``. Each loader returns plain pandas objects;
the inputs are described in docs/DATA_SOURCES.md and hashed in docs/DATA_MANIFEST.md.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
LEGACY_RAW = ROOT / "data" / "raw" / "legacy"


def load_raw_prices(raw_dir: Path = LEGACY_RAW) -> pd.DataFrame:
    """Unadjusted NSE daily bars, one row per (date, symbol). Columns include open, close, volume."""
    raw = pd.read_pickle(raw_dir / "raw_nse_prices.pkl")
    if raw.duplicated(["date", "symbol"]).any():
        raise ValueError("raw_nse_prices.pkl has duplicate (date, symbol) rows")
    return raw


def load_trading_days(raw_dir: Path = LEGACY_RAW) -> pd.DatetimeIndex:
    return pd.to_datetime((raw_dir / "trading_days.txt").read_text().splitlines())


def load_entitlements(raw_dir: Path = LEGACY_RAW) -> pd.DataFrame:
    """Corporate actions by ex-date: share_multiplier (splits/bonuses), cash_per_share, review flag."""
    return pd.read_csv(raw_dir / "parsed_entitlements.csv", parse_dates=["date"]).fillna({"review": ""})


def load_membership(raw_dir: Path = LEGACY_RAW) -> pd.DataFrame:
    """Reconstructed Nifty 200 snapshots: (effective_date, symbol)."""
    return pd.read_csv(raw_dir / "membership_draft.csv", parse_dates=["effective_date"])


def load_etf_prices(raw_dir: Path = LEGACY_RAW) -> pd.DataFrame:
    """Reconciled ETF daily bars (symbol, date, open, close, volume, ...) used for parking fills and marks."""
    return pd.read_csv(raw_dir / "reconciled_etf_prices.csv", parse_dates=["date"])


def load_etf_observations(raw_dir: Path = LEGACY_RAW) -> pd.DataFrame:
    """Raw (unadjusted) NSE ETF bars indexed by (symbol, date); used for trade-capacity checks."""
    return pd.read_csv(raw_dir / "etf_nse_observations.csv", parse_dates=["date"]).set_index(["symbol", "date"])


def load_index_close(days: pd.DatetimeIndex, name: str = "NIFTY50", raw_dir: Path = LEGACY_RAW) -> pd.Series:
    """Index closes from the saved Kite JSON chunks ``prices/<name>_<start>.json``, aligned to ``days``.

    Chunks are read in name order (chronological); where chunks overlap, the earlier chunk's bar is kept.
    Raises if any trading day lacks a close (real data only; no filling).
    """
    bars = []
    for p in sorted((raw_dir / "prices").glob(f"{name}_*.json")):
        payload = json.loads(p.read_text())
        bars.extend(json.loads(payload["response"]["content"][0]["text"]))
    b = pd.DataFrame(bars)
    b["date"] = pd.to_datetime(b.date.str[:10])
    close = b.drop_duplicates("date").set_index("date").close.reindex(days)
    if close.isna().any():
        raise ValueError(f"{name}: no close on {close[close.isna()].index[0].date()}")
    return close
