"""E2 equity delivery charges: rupees per component from a dated, sourced rate table (Phase E sensitivity).

The frozen ledger charges a flat proportional rate (``bam.engine.costs``). Real delivery trades pay STT, stamp
duty, exchange transaction charges, the SEBI fee, GST and DP charges, and those rates have changed over time.
This module never knows a rate itself (hard rule 3): every number comes from a CSV whose rows each carry an
effective period and a source. The format is documented in ``src/bam/data/charges/README.md``; the real table,
``src/bam/data/charges/equity_delivery.csv``, is filled on the owner's PC from official sources.

``load_rates`` refuses a table with overlapping or missing periods, a row without its sources, or a period that
ends before it starts. ``charges`` refuses a date outside the table's span and never falls back to another
period. Nothing here rounds the way a contract note does; amounts are exact rupees before rounding.

GST is the reserved component ``gst``. Its row has basis ``value``, but the value it applies to is the sum of
that day's components marked ``gst_on = yes`` for the same side, not the trade value.

``cost_fn(rates)`` returns a callable with E1's signature ``(side, value, date, symbol) -> rupees``.

Research only, not investment advice.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PATH = ROOT / "src" / "bam" / "data" / "charges" / "equity_delivery.csv"

COLUMNS = ("component", "side", "basis", "rate", "unit", "gst_on", "effective_from", "effective_to",
           "source_url", "source_name", "checked_on")
SIDES = ("buy", "sell")
ROW_SIDES = SIDES + ("both",)
BASES = ("value", "per_order", "per_scrip_sell_day")
# Multiplier that turns ``rate`` in this unit into the amount charged per unit of the basis.
VALUE_UNITS = {"fraction": 1.0, "percent": 1e-2, "per_crore": 1e-7}   # rupees per rupee of value
FLAT_UNITS = {"inr": 1.0}                                            # rupees per order / per scrip sold
GST = "gst"
TOTAL = "total"


class ChargesTableError(ValueError):
    """The rate table failed a check. The message names the file and the offending line(s)."""


@dataclass(frozen=True)
class Rate:
    """One CSV row for one side (a ``both`` row becomes one ``Rate`` per side)."""
    component: str
    side: str            # buy | sell
    basis: str           # value | per_order | per_scrip_sell_day
    rate: float          # as written in the file
    unit: str
    gst_on: bool
    effective_from: date
    effective_to: date   # inclusive
    source_url: str
    source_name: str
    checked_on: date
    line: int            # line number in the CSV (header = 1)

    @property
    def per_unit(self) -> float:
        """Rupees per rupee of value (basis ``value``) or per order / scrip sold (flat bases)."""
        return self.rate * (VALUE_UNITS | FLAT_UNITS)[self.unit]

    def covers(self, d: date) -> bool:
        return self.effective_from <= d <= self.effective_to


@dataclass(frozen=True)
class RateTable:
    """A validated table. ``start``/``end`` is the covered span (inclusive); every component and side covers
    all of it."""
    path: Path
    rates: tuple[Rate, ...]
    components: tuple[str, ...]   # file order of first appearance
    start: date
    end: date

    def on(self, side: str, d: date) -> list[Rate]:
        """The one rate per component that applies to ``side`` on ``d``, in component order."""
        if not self.start <= d <= self.end:
            raise ValueError(f"{d} is outside the charges table span {self.start}..{self.end} ({self.path}); "
                             f"no other period is used")
        by_comp = {r.component: r for r in self.rates if r.side == side and r.covers(d)}
        return [by_comp[c] for c in self.components if c in by_comp]


# --- loading and validation ----------------------------------------------------------------------------

def _date(text: str, field: str, where: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ChargesTableError(f"{where}: {field} {text!r} is not an ISO date (YYYY-MM-DD)") from None


def _parse_row(raw: dict, line: int, path: Path) -> list[Rate]:
    where = f"{path} line {line}"
    row = {k: (raw.get(k) or "").strip() for k in COLUMNS}
    if not row["component"]:
        raise ChargesTableError(f"{where}: component is empty")
    for field in ("source_url", "source_name", "checked_on"):
        if not row[field]:
            raise ChargesTableError(f"{where}: {field} is empty; every row needs its source")
    if not row["source_url"].startswith(("https://", "http://")):
        raise ChargesTableError(f"{where}: source_url {row['source_url']!r} is not an http(s) link")
    if row["side"] not in ROW_SIDES:
        raise ChargesTableError(f"{where}: side {row['side']!r} is not one of {ROW_SIDES}")
    if row["basis"] not in BASES:
        raise ChargesTableError(f"{where}: basis {row['basis']!r} is not one of {BASES}")
    units = VALUE_UNITS if row["basis"] == "value" else FLAT_UNITS
    if row["unit"] not in units:
        raise ChargesTableError(f"{where}: unit {row['unit']!r} does not fit basis {row['basis']!r}; "
                                f"use one of {tuple(units)}")
    if row["gst_on"] not in ("yes", "no"):
        raise ChargesTableError(f"{where}: gst_on {row['gst_on']!r} is not yes or no")
    try:
        rate = float(row["rate"])
    except ValueError:
        raise ChargesTableError(f"{where}: rate {row['rate']!r} is not a number") from None
    if not rate >= 0 or rate == float("inf"):
        raise ChargesTableError(f"{where}: rate {row['rate']!r} must be a finite number >= 0")
    if row["component"] == GST and (row["basis"] != "value" or row["gst_on"] != "no"):
        raise ChargesTableError(f"{where}: the {GST} row needs basis 'value' and gst_on 'no'")
    if row["basis"] == "per_scrip_sell_day" and row["side"] != "sell":
        raise ChargesTableError(f"{where}: basis per_scrip_sell_day applies to side 'sell' only")
    start = _date(row["effective_from"], "effective_from", where)
    end = _date(row["effective_to"], "effective_to", where)
    if start > end:
        raise ChargesTableError(f"{where}: effective_from {start} is after effective_to {end}")
    checked = _date(row["checked_on"], "checked_on", where)
    sides = SIDES if row["side"] == "both" else (row["side"],)
    return [Rate(row["component"], s, row["basis"], rate, row["unit"], row["gst_on"] == "yes", start, end,
                 row["source_url"], row["source_name"], checked, line) for s in sides]


def load_rates(path: Path | str = DEFAULT_PATH) -> RateTable:
    """Read and validate a charges table. Raises ``ChargesTableError`` on the first failed check:

    - the header is exactly ``COLUMNS`` (any order) and the file has at least one row;
    - every row has ``source_url``, ``source_name`` and ``checked_on``, valid dates, a known side, basis and
      unit, and a rate >= 0;
    - ``effective_from <= effective_to``;
    - no two rows for the same component and side overlap (a ``both`` row counts for buy and sell);
    - no gaps: each component and side runs without a break from the table's first ``effective_from`` to its
      last ``effective_to``;
    - if any row has ``gst_on = yes``, the table has a ``gst`` component.
    """
    path = Path(path)
    if not path.is_file():
        raise ChargesTableError(f"{path}: charges table not found")
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        header = tuple(h.strip() for h in (reader.fieldnames or ()))
        if sorted(header) != sorted(COLUMNS):
            missing = sorted(set(COLUMNS) - set(header))
            extra = sorted(set(header) - set(COLUMNS))
            raise ChargesTableError(f"{path}: header must be exactly {COLUMNS}; missing {missing}, extra {extra}")
        reader.fieldnames = list(header)
        rates = [r for line, raw in enumerate(reader, start=2) for r in _parse_row(raw, line, path)]
    if not rates:
        raise ChargesTableError(f"{path}: no rows")

    start = min(r.effective_from for r in rates)
    end = max(r.effective_to for r in rates)
    groups: dict[tuple[str, str], list[Rate]] = {}
    for r in rates:
        groups.setdefault((r.component, r.side), []).append(r)
    components = tuple(dict.fromkeys(r.component for r in rates))
    # A component that exists on one side only (stamp duty on buys) is fine; one that appears for a side must
    # cover that side's whole span.
    for (comp, side), rs in groups.items():
        rs.sort(key=lambda r: r.effective_from)
        label = f"{path}: {comp} ({side})"
        if rs[0].effective_from > start:
            raise ChargesTableError(f"{label} has a gap: starts {rs[0].effective_from}, table starts {start} "
                                    f"(line {rs[0].line}); add a row, at rate 0 if it did not exist yet")
        for a, b in zip(rs, rs[1:]):
            if b.effective_from <= a.effective_to:
                raise ChargesTableError(f"{label} has overlapping periods: lines {a.line} and {b.line} "
                                        f"({a.effective_from}..{a.effective_to} and "
                                        f"{b.effective_from}..{b.effective_to})")
            if b.effective_from != a.effective_to + timedelta(days=1):
                raise ChargesTableError(f"{label} has a gap: {a.effective_to + timedelta(days=1)}.."
                                        f"{b.effective_from - timedelta(days=1)} between lines {a.line} and "
                                        f"{b.line}")
        if rs[-1].effective_to < end:
            raise ChargesTableError(f"{label} has a gap: ends {rs[-1].effective_to}, table ends {end} "
                                    f"(line {rs[-1].line})")
    if any(r.gst_on for r in rates) and GST not in components:
        raise ChargesTableError(f"{path}: rows are marked gst_on = yes but there is no '{GST}' component")
    return RateTable(path, tuple(rates), components, start, end)


# --- charges ---------------------------------------------------------------------------------------------

def _as_date(d) -> date:
    """A ``date``, ``datetime`` / ``pd.Timestamp`` or ISO string, as a calendar date."""
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return date.fromisoformat(str(d))


def charges(side: str, value: float, trade_date, rates: RateTable, *, orders: int = 1,
            scrips_sold: int = 0) -> dict[str, float]:
    """Rupees per component for one side of a delivery trade, plus ``"total"``.

    ``value`` is the traded value in rupees (>= 0). ``orders`` multiplies ``per_order`` rows; ``scrips_sold``
    (the number of different scrips sold from the demat account that day) multiplies ``per_scrip_sell_day``
    rows. The result has a key for every component that applies to ``side`` on ``trade_date`` (zero allowed),
    in table order; ``gst`` is the GST rate times the sum of the ``gst_on`` components. A date outside the
    table's span raises ``ValueError``.
    """
    if side not in SIDES:
        raise ValueError(f"side {side!r} is not one of {SIDES}")
    if not value >= 0 or value == float("inf"):
        raise ValueError(f"value {value!r} must be a finite number >= 0")
    if orders < 0 or scrips_sold < 0:
        raise ValueError("orders and scrips_sold must be >= 0")
    if side == "buy" and scrips_sold:
        raise ValueError("scrips_sold applies to sells only")
    d = _as_date(trade_date)
    applicable = rates.on(side, d)
    base = {"value": value, "per_order": orders, "per_scrip_sell_day": scrips_sold}
    out: dict[str, float] = {}
    gst_base = 0.0
    for r in applicable:
        if r.component == GST:
            continue
        out[r.component] = r.per_unit * base[r.basis]
        if r.gst_on:
            gst_base += out[r.component]
    gst = next((r for r in applicable if r.component == GST), None)
    if gst is not None:
        out[GST] = gst.per_unit * gst_base
    elif gst_base:
        # load_rates guarantees a gst component covering the span, so this is only reachable on one side.
        raise ValueError(f"{d} {side}: components are marked gst_on but the table has no {GST} rate for {side}")
    out[TOTAL] = sum(out.values())
    return out


def cost_fn(rates: RateTable) -> Callable[[str, float, object, str], float]:
    """E1's ``cost_fn``: ``(side, value, date, symbol) -> rupees`` (``charges(...)["total"]``).

    Each call is one trade: one order, and for a sell, one scrip sold that day (``scrips_sold=1``), so DP
    charges are paid once per sell call. That is exact when the ledger sells each symbol at most once per day,
    as the frozen ledger does (one trade per symbol per rebalance). The callable is stateless on purpose: a
    ledger may call it many times while solving for a target value, so it must not remember earlier calls.
    ``value`` may be signed (buy notional > 0, sell notional < 0); its absolute value is used. A zero value is
    no trade and costs nothing. ``symbol`` is accepted for E1's signature and does not change the result.
    """
    def fn(side: str, value: float, d, symbol: str) -> float:
        value = abs(value)
        if value == 0:
            return 0.0
        return charges(side, value, d, rates, orders=1, scrips_sold=1 if side == "sell" else 0)[TOTAL]
    return fn
