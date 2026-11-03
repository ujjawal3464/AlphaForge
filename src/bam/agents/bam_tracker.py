"""C4 BAM Tracker, deterministic part: turns one ``bam snapshot`` into findings (ARCHITECTURE §5.1).

Hard rule 6: every number comes from ``runs/<run_id>/snapshot.json``, never from an LLM. Each finding cites
the exact value it reports as ``runs/<run_id>/snapshot.json#<pointer>`` (``bam.agents.sources``), and its
``value`` is ``canonical_value`` of that value, so the Verifier (C5) can re-read the file and compare text with
text. Claims are fixed templates filled from the snapshot; their number formatting is for reading only.

``snapshot_findings`` reports the snapshot's state; ``state_change_alerts`` compares it with an earlier
snapshot; ``record`` writes both into a ``FindingsStore``. Nothing here reads files, calls the engine or the
network: the caller loads and checks the snapshot (C3 ``get_bam_status`` does the SHA-256 check).

Research only, not investment advice. No claim uses buy/sell wording (``BANNED_WORDS``, tested).
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

from bam.agents.sources import (SNAPSHOT_SOURCE_NAME, canonical_value, escape_token, resolve_pointer,
                               snapshot_source_url)

AGENT = "bam_tracker"
TOPIC = "BAM"
# An alert fires when the next review is this many sessions away or fewer (sessions after as_of, up to and
# including the review date). Open question for the owner (docs/handoff_C4.md).
ALERT_SESSIONS = 2
# Never in a claim: whole words, case-insensitive. The same list as the Verifier's (C5).
BANNED_WORDS = ("buy", "sell", "recommend", "target price", "should", "accumulate", "exit")

# Plain-English names of the six breadth tests, in the snapshot's order (bam.analytics.snapshot.COMPONENTS).
COMPONENT_LABELS = {
    "relative_55_vs_nifty50": "55-session return above NIFTY50's",
    "rsi14_above_50": "14-session RSI above 50",
    "close_above_sma20": "close above its 20-session average",
    "close_above_sma50": "close above its 50-session average",
    "close_above_sma100": "close above its 100-session average",
    "close_above_sma200": "close above its 200-session average",
}


def _pct(x: float) -> str:
    """A 0..1 fraction as a percentage with two decimals, for reading only (``0.2956`` → ``29.56%``)."""
    return f"{x * 100:.2f}%"


def _gate_pct(gate: float) -> str:
    return f"{gate * 100:g}%"


def _names(symbols: Iterable[str]) -> str:
    return ", ".join(symbols) or "none"


def _check_snapshot(snapshot: dict) -> str:
    if not isinstance(snapshot, dict) or snapshot.get("kind") != "bam snapshot":
        raise ValueError("not a bam snapshot: expected a dict with kind 'bam snapshot'")
    if not snapshot.get("as_of"):
        raise ValueError("snapshot has no as_of date")
    return snapshot["as_of"]


def _finding(snapshot: dict, run_id: str, pointer: str, claim: str, unit: str | None = None,
             subject_type: str = "topic", subject: str = TOPIC) -> dict:
    """One finding's ``FindingsStore.add_finding`` keyword arguments, minus ``run_id`` and ``created_at``."""
    return {"agent": AGENT, "subject_type": subject_type, "subject": subject, "claim": claim,
            "value": canonical_value(resolve_pointer(snapshot, pointer)), "unit": unit,
            "source_url": snapshot_source_url(run_id, pointer), "source_name": SNAPSHOT_SOURCE_NAME,
            "as_of": snapshot["as_of"]}


def _review_note(snapshot: dict) -> str:
    r = snapshot.get("is_review_date")
    if r is True:
        return f"{snapshot['as_of']} is a review date"
    if r is False:
        return f"{snapshot['as_of']} is not a review date; BAM changes positions only after review dates"
    return f"whether {snapshot['as_of']} is a review date is unknown (end of the trading calendar)"


def snapshot_findings(snapshot: dict, run_id: str) -> list[dict]:
    """The BAM Tracker's findings for one snapshot, in a fixed order (module docstring).

    ``run_id`` is the snapshot's folder under ``runs/``. Order: breadth, its six components, distance to the
    gate, gate_if_reviewed_today, BAM state, next review date, eligible count, members without a close, the
    candidate list, then each candidate (snapshot order) with its momentum rank and its alpha rank.
    """
    as_of = _check_snapshot(snapshot)
    b = snapshot["breadth"]
    gate = _gate_pct(b["gate"])
    out = []

    # Breadth and distance to the gate.
    if b["value"] is None:
        out.append(_finding(snapshot, run_id, "/breadth/value",
                            f"Nifty 200 breadth is not available on {as_of}: no member is breadth-eligible.",
                            "fraction"))
    else:
        side = "below" if b["value"] < b["gate"] else "at or above"
        out.append(_finding(snapshot, run_id, "/breadth/value",
                            f"Nifty 200 breadth is {_pct(b['value'])} on {as_of}, {side} the {gate} gate by "
                            f"{abs(b['distance_to_gate_pp']):.2f} points.", "fraction"))
    for name, share in b["components"].items():
        label = COMPONENT_LABELS.get(name, name)
        ptr = "/breadth/components/" + escape_token(name)
        claim = (f"Breadth test '{label}': not available on {as_of} (no breadth-eligible member)." if share is None
                 else f"Breadth test '{label}': {_pct(share)} of breadth-eligible members pass on {as_of}.")
        out.append(_finding(snapshot, run_id, ptr, claim, "fraction"))
    d = b["distance_to_gate_pp"]
    if d is None:
        claim = f"Distance of breadth to the {gate} gate is not available on {as_of}."
    elif d < 0:
        claim = f"Breadth is {abs(d):.2f} percentage points below the {gate} gate on {as_of}."
    else:
        claim = f"Breadth is {d:.2f} percentage points at or above the {gate} gate on {as_of}."
    out.append(_finding(snapshot, run_id, "/breadth/distance_to_gate_pp", claim, "pp"))

    # The frozen rule applied to this close, and the state from the latest review.
    out.append(_finding(snapshot, run_id, "/gate_if_reviewed_today",
                        f"Applying the frozen BAM rule to the {as_of} close gives "
                        f"'{snapshot['gate_if_reviewed_today']}' ({_review_note(snapshot)})."))
    st = snapshot["bam_state"]
    if st["state"] is None:
        claim = f"BAM has no state yet on {as_of}: no review on or before that date."
    else:
        claim = (f"BAM state is '{st['state']}' from the review of {st['from_review']}, with "
                 f"{len(st['target'])} target stock(s): {_names(st['target'])}.")
    out.append(_finding(snapshot, run_id, "/bam_state/state", claim))

    # Next review. A JSON null stays "null"; the reason comes from the snapshot's caveats, never a guess.
    nxt = snapshot["next_review_date"]
    if nxt is None:
        why = [c for c in snapshot.get("caveats", []) if c.startswith("Next review date unknown")]
        reason = why[0].split(":", 1)[1].strip() if why and ":" in why[0] else "the snapshot gives no reason"
        claim = f"The next BAM review date after {as_of} is unknown: {reason}"
    else:
        claim = f"The next BAM review date after {as_of} is {nxt}."
    out.append(_finding(snapshot, run_id, "/next_review_date", claim, "date"))

    # Universe.
    u = snapshot["universe"]
    out.append(_finding(snapshot, run_id, "/universe/breadth_eligible",
                        f"{u['breadth_eligible']} of {u['members']} Nifty 200 members are breadth-eligible on "
                        f"{as_of}.", "count"))
    gaps = u["members_without_close"]
    claim = (f"Every Nifty 200 member has a close on {as_of}." if not gaps else
             f"{len(gaps)} Nifty 200 member(s) have no close on {as_of} and are left out of breadth: "
             f"{_names(gaps)}. No price is carried forward.")
    out.append(_finding(snapshot, run_id, "/universe/members_without_close", claim))

    # Candidates: the stocks in both top-10 lists, then each one's two ranks.
    cands = snapshot["candidates"]
    claim = (f"No stock is in both the momentum and the alpha top 10 on {as_of}." if not cands else
             f"{len(cands)} stock(s) are in both the momentum and the alpha top 10 on {as_of}: {_names(cands)}.")
    out.append(_finding(snapshot, run_id, "/candidates", claim))
    for sym in cands:
        for key, label in (("momentum_top10", "momentum"), ("alpha_top10", "alpha")):
            idx = [i for i, r in enumerate(snapshot[key]) if r["symbol"] == sym]
            if len(idx) != 1:
                raise ValueError(f"candidate {sym} appears {len(idx)} times in {key}; the snapshot is inconsistent")
            rank = snapshot[key][idx[0]]["rank"]
            out.append(_finding(snapshot, run_id, f"/{key}/{idx[0]}/rank",
                                f"{sym} ranks {rank} in the {label} top 10 on {as_of}.", "rank",
                                subject_type="stock", subject=sym))
    return out


def _sessions_until(trading_days: Iterable, as_of: str, review: str) -> int | None:
    """Sessions after ``as_of`` up to and including ``review`` in the calendar; None if either is not in it."""
    days = {_to_date(d) for d in trading_days}
    a, r = date.fromisoformat(as_of), date.fromisoformat(review)
    if a not in days or r not in days:
        return None
    return sum(a < d <= r for d in days)


def _to_date(d) -> date:
    """A calendar entry as a date: a ``date``, a ``datetime``/``pandas.Timestamp`` or ``YYYY-MM-DD`` text."""
    if isinstance(d, date) and not isinstance(d, datetime):
        return d
    if hasattr(d, "date") and callable(d.date):
        return d.date()
    return date.fromisoformat(str(d))


def state_change_alerts(prev: dict | None, curr: dict, run_id: str, *, trading_days: Iterable | None = None) -> list[dict]:
    """Alerts on ``curr`` (its folder is ``run_id``), each a finding whose claim starts "Alert:" and whose value
    cites ``curr``. Order: gate crossing, state change, candidate change, review soon.

    The first three need ``prev``, an earlier snapshot (as_of strictly before ``curr``'s); with no ``prev`` they
    are skipped. The review-soon alert counts sessions in ``trading_days`` (the ``trading_days.txt`` calendar);
    without a calendar, or if a date is not in it, sessions are not counted and no alert is made (holidays are
    never guessed).
    """
    as_of = _check_snapshot(curr)
    out = []
    if prev is not None:
        p_as_of = _check_snapshot(prev)
        if p_as_of >= as_of:
            raise ValueError(f"previous snapshot ({p_as_of}) is not earlier than the current one ({as_of})")
        pb, cb, gate = prev["breadth"]["value"], curr["breadth"]["value"], curr["breadth"]["gate"]
        if pb is not None and cb is not None and (pb >= gate) != (cb >= gate):
            way = "rose to or above" if cb >= gate else "fell below"
            out.append(_finding(curr, run_id, "/breadth/value",
                                f"Alert: Nifty 200 breadth {way} the {_gate_pct(gate)} gate: {_pct(pb)} on {p_as_of}, "
                                f"{_pct(cb)} on {as_of}.", "fraction"))
        ps, cs = prev["bam_state"]["state"], curr["bam_state"]["state"]
        if ps != cs:
            out.append(_finding(curr, run_id, "/bam_state/state",
                                f"Alert: BAM state changed from '{ps or 'none (no review yet)'}' on {p_as_of} to "
                                f"'{cs or 'none (no review yet)'}' on {as_of} (review of "
                                f"{curr['bam_state']['from_review']})."))
        added = sorted(set(curr["candidates"]) - set(prev["candidates"]))
        removed = sorted(set(prev["candidates"]) - set(curr["candidates"]))
        if added or removed:
            out.append(_finding(curr, run_id, "/candidates",
                                f"Alert: the stocks in both top 10s changed between {p_as_of} and {as_of}: added "
                                f"{_names(added)}; removed {_names(removed)}."))
    nxt = curr["next_review_date"]
    if nxt is not None and trading_days is not None:
        n = _sessions_until(trading_days, as_of, nxt)
        if n is not None and n <= ALERT_SESSIONS:
            out.append(_finding(curr, run_id, "/next_review_date",
                                f"Alert: the next BAM review is on {nxt}, {n} session(s) after {as_of}.", "date"))
    return out


def record(store, run_id: str, snapshot: dict, snapshot_run_id: str, prev: dict | None = None, *,
           trading_days: Iterable | None = None, created_at: datetime | None = None) -> list[int]:
    """Add ``snapshot_findings`` then ``state_change_alerts`` to ``store`` under the store run ``run_id``.

    ``snapshot_run_id`` is the snapshot's folder under ``runs/`` (cited in every source link). Returns the new
    finding ids in insertion order. Everything is built first, so a malformed snapshot adds nothing.
    """
    items = snapshot_findings(snapshot, snapshot_run_id) + state_change_alerts(
        prev, snapshot, snapshot_run_id, trading_days=trading_days)
    return [store.add_finding(run_id=run_id, created_at=created_at, **kw) for kw in items]
