"""C6 usage log: tokens, turns and reported cost of every agent invocation (ARCHITECTURE §5.4, DECISIONS).

The API budget is not set yet; the plan is to measure tokens per agent first. Each agent invocation adds one row
to the ``agent_usage`` table, in the same SQLite file as the findings store (default ``data/findings.db``) but in
its own table. Standard library ``sqlite3`` only. Creating the schema is idempotent and never touches the
findings tables.

Hard rule 3 applies here too. ``from_sdk_result`` reads the numbers the Agent SDK reported and nothing else: a
missing token count is an error, not 0, and ``cost_usd`` is stored only when the SDK reported it. Cost is never
worked out from a price table, so totals say how many rows had no reported cost.

Rows are append-only. There is no API to change or delete one, and triggers abort any UPDATE or DELETE made
outside this module, the same approach as C2.

Research only, not investment advice.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from bam.agents.findings import AGENTS, DEFAULT_PATH, _Txn

USAGE_STATUSES = ("ok", "error")
TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens")
# Our column name -> key in the SDK's ``ResultMessage.usage`` dict (Anthropic API usage names).
SDK_TOKEN_KEYS = {
    "input_tokens": "input_tokens",
    "output_tokens": "output_tokens",
    "cache_read_tokens": "cache_read_input_tokens",
    "cache_creation_tokens": "cache_creation_input_tokens",
}

# Column order of ``agent_usage``; also the key set of every row dict this module returns.
USAGE_COLUMNS = ("id", "run_id", "agent", "model", "started_at", "finished_at", *TOKEN_FIELDS, "cost_usd",
                 "num_turns", "status", "error")

_q = lambda xs: ", ".join(f"'{x}'" for x in xs)  # noqa: E731  (constants only, never user input)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS agent_usage (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id                TEXT NOT NULL CHECK (length(trim(run_id)) > 0),
    agent                 TEXT NOT NULL CHECK (agent IN ({_q(AGENTS)})),
    model                 TEXT NOT NULL CHECK (length(trim(model)) > 0),
    started_at            TEXT NOT NULL,
    finished_at           TEXT NOT NULL CHECK (finished_at >= started_at),
    input_tokens          INTEGER NOT NULL CHECK (input_tokens >= 0),
    output_tokens         INTEGER NOT NULL CHECK (output_tokens >= 0),
    cache_read_tokens     INTEGER NOT NULL CHECK (cache_read_tokens >= 0),
    cache_creation_tokens INTEGER NOT NULL CHECK (cache_creation_tokens >= 0),
    cost_usd              REAL CHECK (cost_usd IS NULL OR cost_usd >= 0),
    num_turns             INTEGER NOT NULL CHECK (num_turns >= 0),
    status                TEXT NOT NULL CHECK (status IN ({_q(USAGE_STATUSES)})),
    error                 TEXT
);
CREATE INDEX IF NOT EXISTS agent_usage_run ON agent_usage(run_id);
CREATE INDEX IF NOT EXISTS agent_usage_started ON agent_usage(started_at);
CREATE TRIGGER IF NOT EXISTS agent_usage_no_delete BEFORE DELETE ON agent_usage
BEGIN
    SELECT RAISE(ABORT, 'agent usage rows are append-only: delete is not allowed');
END;
CREATE TRIGGER IF NOT EXISTS agent_usage_no_update BEFORE UPDATE ON agent_usage
BEGIN
    SELECT RAISE(ABORT, 'agent usage rows are append-only: update is not allowed');
END;
"""


class InvalidUsageError(ValueError):
    """A usage row or SDK result broke a rule. The message says which."""


def _utc_iso(t, name: str) -> str:
    """An aware datetime as UTC ISO text with microseconds, so short invocations keep their order."""
    if not isinstance(t, datetime):
        raise InvalidUsageError(f"{name} must be a datetime, not {type(t).__name__}")
    if t.tzinfo is None or t.utcoffset() is None:
        raise InvalidUsageError(f"{name} {t!r} has no time zone; pass an aware datetime (UTC)")
    return t.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _blank(s) -> bool:
    return s is None or not isinstance(s, str) or not s.strip()


def _count(value, name: str) -> int:
    """A token or turn count: an int (not a bool) of 0 or more."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidUsageError(f"{name} must be an integer, not {type(value).__name__} ({value!r})")
    if value < 0:
        raise InvalidUsageError(f"{name} is {value}; counts can't be negative")
    return value


def _cost(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidUsageError(f"cost_usd must be a number or None, not {type(value).__name__}")
    if not math.isfinite(value) or value < 0:
        raise InvalidUsageError(f"cost_usd {value!r} is not a real amount of 0 or more")
    return float(value)


def _field(obj, name: str):
    """``obj.name`` or ``obj[name]``; ``KeyError`` if neither exists."""
    if isinstance(obj, dict):
        return obj[name]
    try:
        return getattr(obj, name)
    except AttributeError:
        raise KeyError(name) from None


def from_sdk_result(result) -> dict:
    """Map a Claude Agent SDK ``ResultMessage`` (or a dict shaped like one) to ``UsageLog.record`` arguments.

    Reads ``usage.input_tokens``, ``usage.output_tokens``, ``usage.cache_read_input_tokens``,
    ``usage.cache_creation_input_tokens``, ``total_cost_usd`` and ``num_turns``. The SDK is not imported: both
    the result and its ``usage`` may be objects or dicts.

    A missing (or None) token count or ``num_turns`` raises ``InvalidUsageError``: it is never taken as 0.
    ``cost_usd`` is ``total_cost_usd`` when the SDK reported it and None otherwise; it is never computed.
    """
    try:
        usage = _field(result, "usage")
    except KeyError:
        raise InvalidUsageError("SDK result has no usage: token counts are missing") from None
    if usage is None:
        raise InvalidUsageError("SDK result usage is None: token counts are missing")
    out = {}
    for col, key in SDK_TOKEN_KEYS.items():
        try:
            v = _field(usage, key)
        except KeyError:
            raise InvalidUsageError(f"SDK result usage has no {key}: a missing token count is not 0") from None
        if v is None:
            raise InvalidUsageError(f"SDK result usage.{key} is None: a missing token count is not 0")
        out[col] = _count(v, f"usage.{key}")
    try:
        turns = _field(result, "num_turns")
    except KeyError:
        raise InvalidUsageError("SDK result has no num_turns") from None
    if turns is None:
        raise InvalidUsageError("SDK result num_turns is None")
    out["num_turns"] = _count(turns, "num_turns")
    try:
        cost = _field(result, "total_cost_usd")
    except KeyError:
        cost = None   # not reported: stored as NULL, never estimated
    out["cost_usd"] = _cost(cost)
    return out


def _totals(rows: list[dict]) -> dict:
    """Totals over usage rows, keys sorted. ``cost_usd`` sums reported costs only (None if no row reported one);
    ``cost_unreported`` counts the rows without a reported cost, so a partial sum is never mistaken for a full one.
    """
    costs = [r["cost_usd"] for r in rows if r["cost_usd"] is not None]
    t = {f: sum(r[f] for r in rows) for f in TOKEN_FIELDS}
    t.update(
        invocations=len(rows),
        ok=sum(r["status"] == "ok" for r in rows),
        errors=sum(r["status"] == "error" for r in rows),
        num_turns=sum(r["num_turns"] for r in rows),
        cost_usd=math.fsum(costs) if costs else None,
        cost_unreported=len(rows) - len(costs),
    )
    return {k: t[k] for k in sorted(t)}


class UsageLog:
    """The ``agent_usage`` table in the SQLite file at ``path`` (default ``data/findings.db``).

    Each call opens and closes its own connection, as ``FindingsStore`` does (Windows file locks), and each write
    is its own transaction.
    """

    def __init__(self, path: str | Path = DEFAULT_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.executescript(SCHEMA)

    def _connect(self):
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        return _Txn(con)

    # --- write (append-only) --------------------------------------------------------------------------

    def record(self, *, run_id: str, agent: str, model: str, started_at: datetime, finished_at: datetime,
               input_tokens: int, output_tokens: int, cache_read_tokens: int, cache_creation_tokens: int,
               num_turns: int, cost_usd: float | None = None, status: str = "ok",
               error: str | None = None) -> int:
        """Validate and insert one invocation; return its id. Raises ``InvalidUsageError`` on any rule break.

        Use with ``from_sdk_result``: ``log.record(run_id=..., agent=..., model=..., started_at=...,
        finished_at=..., **from_sdk_result(result))``. ``status="error"`` needs an ``error`` text; ``"ok"`` must
        have none.
        """
        if _blank(run_id):
            raise InvalidUsageError("run_id is empty")
        if agent not in AGENTS:
            raise InvalidUsageError(f"unknown agent {agent!r}; the roster is {', '.join(AGENTS)}")
        if _blank(model):
            raise InvalidUsageError("model is empty: name the model the invocation ran on")
        start = _utc_iso(started_at, "started_at")
        finish = _utc_iso(finished_at, "finished_at")
        if finished_at < started_at:
            raise InvalidUsageError(f"finished_at {finish} is before started_at {start}")
        tokens = {f: _count(v, f) for f, v in zip(TOKEN_FIELDS, (input_tokens, output_tokens, cache_read_tokens,
                                                                  cache_creation_tokens))}
        turns = _count(num_turns, "num_turns")
        cost = _cost(cost_usd)
        if status not in USAGE_STATUSES:
            raise InvalidUsageError(f"status {status!r} is not 'ok' or 'error'")
        if error is not None and not isinstance(error, str):
            raise InvalidUsageError(f"error must be text or None, not {type(error).__name__}")
        error = None if _blank(error) else error.strip()
        if status == "error" and error is None:
            raise InvalidUsageError("status is 'error' but no error text was given")
        if status == "ok" and error is not None:
            raise InvalidUsageError("status is 'ok' but an error text was given")
        with self._connect() as con:
            cur = con.execute(
                f"INSERT INTO agent_usage ({', '.join(USAGE_COLUMNS[1:])}) "
                f"VALUES ({', '.join('?' * (len(USAGE_COLUMNS) - 1))})",
                (run_id.strip(), agent, model.strip(), start, finish, *tokens.values(), cost, turns, status, error))
            return cur.lastrowid

    # --- queries --------------------------------------------------------------------------------------

    def usage_for_run(self, run_id: str) -> list[dict]:
        """Every row of ``run_id``, in id order."""
        return self._select("WHERE run_id = ?", (run_id,))

    def summary_by_agent(self, since: datetime | None = None, until: datetime | None = None) -> list[dict]:
        """Totals and a count per (agent, model) over rows with ``since <= started_at < until``.

        Either bound may be None (open). Bounds must be aware datetimes. Sorted by agent, then model.
        """
        where, params = [], []
        if since is not None:
            where.append("started_at >= ?")
            params.append(_utc_iso(since, "since"))
        if until is not None:
            where.append("started_at < ?")
            params.append(_utc_iso(until, "until"))
        rows = self._select(("WHERE " + " AND ".join(where)) if where else "", tuple(params))
        groups: dict[tuple[str, str], list[dict]] = {}
        for r in rows:
            groups.setdefault((r["agent"], r["model"]), []).append(r)
        return [{"agent": a, "model": m, **_totals(groups[(a, m)])} for a, m in sorted(groups)]

    def to_snapshot_section(self, run_id: str) -> dict:
        """The usage part of ``snapshot.json`` for one run, JSON-ready with sorted keys.

        ``{"by_agent": {agent: {totals..., "models": [...]}}, "run_id": ..., "total": {totals...}}``. Agents
        are sorted and appear only if they ran. A run with no rows gives an empty ``by_agent`` and zero totals.
        """
        rows = self.usage_for_run(run_id)
        by_agent: dict[str, list[dict]] = {}
        for r in rows:
            by_agent.setdefault(r["agent"], []).append(r)
        section = {}
        for a in sorted(by_agent):
            t = _totals(by_agent[a])
            t["models"] = sorted({r["model"] for r in by_agent[a]})
            section[a] = {k: t[k] for k in sorted(t)}
        return {"by_agent": section, "run_id": run_id, "total": _totals(rows)}

    def _select(self, where: str, params: tuple) -> list[dict]:
        with self._connect() as con:
            rows = con.execute(f"SELECT {', '.join(USAGE_COLUMNS)} FROM agent_usage {where} ORDER BY id",
                               params).fetchall()
        return [dict(r) for r in rows]
