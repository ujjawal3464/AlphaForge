"""C7 daily run: BAM Tracker, Verifier and the Orchestrator's brief, wired into one run (ARCHITECTURE §5.4).

``run_daily(snapshot_run_id)`` takes one hash-checked ``bam snapshot`` folder and writes a new
``runs/agents_<as_of>_<UTC time>/`` folder. The steps, in order:

1. **Start.** Refuse a snapshot that ``bam_data.get_bam_status`` does not return ``ok`` (missing, tampered,
   outside ``runs/``) and an existing run folder; then start the run in the ``FindingsStore``.
2. **BAM Tracker** (deterministic, no LLM): ``bam_tracker.record`` on the snapshot, with the latest earlier
   snapshot as ``prev`` and the ``data/raw/legacy/trading_days.txt`` calendar when that file exists.
3. **Verifier** (deterministic): ``verifier.verify_run``.
4. **Brief**, the only LLM step: the Orchestrator agent gets the verified findings as JSON and the read-only
   ``bam-data`` tools, and writes a short brief in which every sentence with a number cites ``[F<id>]``.
5. **Gate:** ``verifier.brief_numbers_supported`` and ``verifier.banned_words_in``. Any problem blocks the brief;
   the agent gets the problems back and one more try. A brief still blocked is written as ``brief_blocked.md``
   (the problems only, never the draft) and no ``brief.md``.
6. **Write** ``brief.md`` (ends with the disclaimer), ``agents_section.json`` (``FindingsStore`` and ``UsageLog``
   snapshot sections) and ``manifest.json`` (command, git, snapshot hash, models, SDK version, output hashes).
   The findings run is finished ``completed``, or ``failed`` with the reason in the manifest.

Every agent call, failed ones included, is one ``UsageLog`` row. ``dry_run=True`` swaps the model for
``DryRunClient``: a fixed, correctly cited brief built from the verified findings, logged with zero tokens and
``model="dry-run"``. It makes no network call and needs no SDK, so the whole pipeline can be checked before any
paid call.

Nothing here calls Kite or places orders. Files are written only in the new run folder and the findings database
(``db_path``, default ``data/findings.db``). The SDK is imported only inside ``SdkClient``.

Research only, not investment advice.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import platform
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from importlib import metadata
from pathlib import Path
from typing import Any

from bam.agents import bam_data, bam_tracker, verifier
from bam.agents.findings import FindingsStore
from bam.agents.roster import BAM_DATA_SERVER, AgentSpec, build_specs
from bam.agents.sources import SNAPSHOT_FILE, parse_snapshot_source_url
from bam.agents.tools import KITE_FORBIDDEN, assert_readonly
from bam.agents.usage import TOKEN_FIELDS, UsageLog, from_sdk_result
from bam.agents.wording import DISCLAIMER

ROOT = bam_data.ROOT
TRADING_DAYS = Path("data") / "raw" / "legacy" / "trading_days.txt"   # relative to root
BRIEF_FILE, BLOCKED_FILE = "brief.md", "brief_blocked.md"
SECTION_FILE, MANIFEST_FILE = "agents_section.json", "manifest.json"
MAX_ATTEMPTS = 2            # the first brief and at most one retry
DRY_RUN_MODEL = "dry-run"
SDK_PACKAGE = "claude-agent-sdk"
MAX_TURNS = 8               # per agent call: a brief needs a few tool calls at most


class RunRefusedError(SystemExit):
    """The run was refused before anything was written (bad snapshot, existing run folder or run id)."""


class AgentCallError(RuntimeError):
    """An agent call failed. ``result`` is the SDK's ``ResultMessage`` when it reported one (its token counts are
    then logged), else None."""

    def __init__(self, message: str, result: Any = None):
        super().__init__(message)
        self.result = result


@dataclass(frozen=True)
class AgentReply:
    """What a client returns for one agent call: the final text, the SDK result (a ``ResultMessage`` or a dict
    shaped like one, read by ``usage.from_sdk_result``) and the model that ran."""
    text: str
    result: Any
    model: str


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sdk_version() -> str | None:
    """The installed ``claude-agent-sdk`` version, or None when it is not installed (dry runs need none)."""
    try:
        return metadata.version(SDK_PACKAGE)
    except metadata.PackageNotFoundError:
        return None


# --- clients ------------------------------------------------------------------------------------------

class SdkClient:
    """Runs one agent through the Claude Agent SDK (live, paid). Built only when ``run_daily`` is not a dry run
    and no client is given.

    The agent gets exactly its spec's tools: no built-in tools (``tools=[]``), only the ``bam-data`` server
    (``strict_mcp_config``, so no other configured MCP server, Kite included, is loaded), no settings files, and
    ``permission_mode="dontAsk"`` so anything not pre-approved is denied. Forbidden Kite names are also listed as
    disallowed, and the tool list is checked with ``assert_readonly`` before every call.
    """

    def __init__(self, root: Path = ROOT, db_path: Path | None = None, max_turns: int = MAX_TURNS):
        self.root, self.db_path, self.max_turns = Path(root), db_path, max_turns

    def run(self, spec: AgentSpec, prompt: str) -> AgentReply:
        return asyncio.run(self._run(spec, prompt))

    async def _run(self, spec: AgentSpec, prompt: str) -> AgentReply:
        from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, TextBlock, query

        from bam.agents.mcp_bam_data import build_server

        assert_readonly(spec.allowed_tools)
        options = ClaudeAgentOptions(
            model=spec.model, system_prompt=spec.system_prompt, tools=[], allowed_tools=list(spec.allowed_tools),
            disallowed_tools=sorted(f"mcp__kite__{n}" for n in KITE_FORBIDDEN),
            mcp_servers={BAM_DATA_SERVER: build_server(self.root, self.db_path)}, strict_mcp_config=True,
            setting_sources=[], permission_mode="dontAsk", max_turns=self.max_turns, cwd=str(self.root))
        last_text, result = "", None
        async for msg in query(prompt=prompt, options=options):
            if isinstance(msg, AssistantMessage):
                text = "".join(b.text for b in msg.content if isinstance(b, TextBlock))
                if text.strip():
                    last_text = text
            elif isinstance(msg, ResultMessage):
                result = msg
        if result is None:
            raise AgentCallError("the SDK returned no ResultMessage")
        if result.is_error:
            raise AgentCallError(f"agent call ended with {result.subtype}: {result.errors or result.result}", result)
        return AgentReply(text=result.result or last_text, result=result, model=spec.model)


class DryRunClient:
    """No model: returns ``dry_run_brief`` of the verified findings, with zero tokens and ``model="dry-run"``."""

    model = DRY_RUN_MODEL

    def __init__(self, findings: list[dict]):
        self.findings = findings

    def run(self, spec: AgentSpec, prompt: str) -> AgentReply:
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                 "cache_creation_input_tokens": 0}
        return AgentReply(text=dry_run_brief(self.findings),
                          result={"usage": usage, "num_turns": 0, "total_cost_usd": 0.0}, model=DRY_RUN_MODEL)


def _label(source_url: str) -> str:
    """A readable name for a finding's snapshot value: the pointer's keys, list indexes dropped
    (``/momentum_top10/0/rank`` → ``momentum_top10 rank``), so no stray digit enters a dry-run sentence."""
    parsed = parse_snapshot_source_url(source_url)
    pointer = parsed[1] if parsed else ""
    return " ".join(s.replace("~1", "/").replace("~0", "~") for s in pointer.split("/") if s and not s.isdigit())


def _shown(value: str, unit: str | None) -> str | None:
    """A numeric finding value as a dry-run brief shows it: a fraction as a percentage to 2 decimals, points to
    2 decimals with their sign, anything else in full. None if the value is not a finite number."""
    try:
        v = Decimal(value)
    except (InvalidOperation, TypeError):
        return None
    if not v.is_finite():
        return None
    if unit == "fraction" and 0 <= v <= 1:
        return format((v * 100).quantize(Decimal("0.01"), ROUND_HALF_EVEN), "f") + "%"
    if unit == "pp":
        return format(v.quantize(Decimal("0.01"), ROUND_HALF_EVEN), "f") + " pp"
    return format(v, "f")


def dry_run_brief(findings: list[dict]) -> str:
    """One sentence per verified finding, each citing it: numbers as ``_shown``, other values quoted as stored."""
    lines = []
    for f in findings:
        if f["verifier_status"] != "verified":
            continue
        shown = _shown(f["value"], f["unit"]) if f["value"] is not None else None
        what = f"{f['subject']} {_label(f['source_url'])}".strip()
        if f["claim"].startswith("Alert:"):
            what = f"Alert, {what}"
        value = shown if shown is not None else f"'{f['value']}'"
        lines.append(f"{what} is {value} as of {f['as_of']} [F{f['id']}].")
    return "\n".join(lines)


# --- steps --------------------------------------------------------------------------------------------

def _previous_snapshot(root: Path, as_of: str, caveats: list[str]) -> tuple[str | None, dict | None]:
    """The latest hash-checked snapshot dated strictly before ``as_of`` (ties: the last run id), or (None, None)."""
    listing = bam_data.list_snapshots(root)
    if not listing["ok"]:
        caveats.append(f"No earlier snapshot, so no state-change alerts: {listing['error']}")
        return None, None
    caveats += [c for c in listing["caveats"] if c.startswith("skipped ")]
    earlier = [r for r in listing["data"] if r["as_of"] < as_of]
    if not earlier:
        caveats.append(f"No snapshot dated before {as_of}, so no state-change alerts.")
        return None, None
    prev_id = earlier[-1]["run_id"]
    status = bam_data.get_bam_status(prev_id, root)
    if not status["ok"]:
        caveats.append(f"Earlier snapshot {prev_id} could not be read, so no state-change alerts: {status['error']}")
        return None, None
    return prev_id, status["data"]


def _calendar(root: Path, caveats: list[str]) -> tuple[list[date] | None, dict | None]:
    """The sessions in ``data/raw/legacy/trading_days.txt`` and the file's hash; (None, None) with a caveat when
    the file is missing or a line is not a date. Holidays are never guessed."""
    p = Path(root) / TRADING_DAYS
    if not p.is_file():
        caveats.append(f"No trading calendar ({TRADING_DAYS.as_posix()} missing): the 'review soon' alert is off.")
        return None, None
    days = []
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            days.append(date.fromisoformat(line.strip()[:10]))
        except ValueError:
            caveats.append(f"Trading calendar line {n} is not a date ({line.strip()[:30]!r}): the 'review soon' "
                           "alert is off.")
            return None, None
    return days, {"path": TRADING_DAYS.as_posix(), "sha256": _sha256(p), "sessions": len(days)}


def brief_prompt(findings: list[dict], snapshot_run_id: str, as_of: str) -> str:
    """The Orchestrator's task: the verified findings as JSON, then the citation rules."""
    rows = [{k: f[k] for k in ("id", "subject", "claim", "value", "unit", "as_of", "source_url")} for f in findings]
    return (
        f"Findings for the bam snapshot run {snapshot_run_id}, as of {as_of}. Each one was checked against its "
        f"source by the Verifier. JSON:\n{json.dumps(rows, indent=1, ensure_ascii=False)}\n\n"
        "Write the daily brief: 3 to 8 short sentences of plain English on BAM's breadth, state, candidates, next "
        "review and any alert. Rules:\n"
        "- Every sentence ends with the citation [F<id>] of each finding it comes from, one id per bracket, e.g. "
        "[F3] [F7]. This holds for sentences without numbers too: state nothing that no finding supports.\n"
        "- Start a sentence with \"Alert\" only to report a finding whose claim starts \"Alert:\", and cite it. "
        "If there is no such finding, write no alert.\n"
        "- A number must be that finding's value, rounded if you like. A fraction may be shown as a percentage "
        "(0.2956 as 29.56%). Keep a negative sign (-20.44 pp, never 20.44 below).\n"
        "- Dates in YYYY-MM-DD form need no citation. Use no other number.\n"
        "- One full stop per sentence, at its end.\n"
        "- No heading and no disclaimer: both are added for you, so leave out the closing disclaimer line your "
        "instructions mention. Reply with the brief text only."
    )


def retry_prompt(first_prompt: str, draft: str, problems: list[str]) -> str:
    return (f"{first_prompt}\n\nYour previous brief was blocked by the Verifier's gate:\n"
            + "\n".join(f"- {p}" for p in problems)
            + f"\n\nPrevious brief:\n{draft}\n\nWrite it again and fix every problem.")


def check_brief(text: str, store: FindingsStore, run_id: str) -> list[str]:
    """The gate: an empty list passes. Numbers and citations (``brief_numbers_supported``), every other claim
    cited and no invented alerts (``brief_claims_cited``), then banned words. The disclaimer is ignored: the
    template adds it, and ``run_daily`` strips the model's own copy first."""
    text = verifier.strip_disclaimer(text)
    if not text.strip():
        return ["brief is empty"]
    return (verifier.brief_numbers_supported(text, store, run_id)
            + verifier.brief_claims_cited(text, store, run_id)
            + [f"banned wording: {w!r}" for w in verifier.banned_words_in(text)])


def _call_agent(client, spec: AgentSpec, prompt: str, usage: UsageLog, run_id: str) -> AgentReply:
    """One agent call and its usage row. A failed call is logged as ``error`` and re-raised.

    An error row uses the token counts of the SDK result attached to the error when there is one; otherwise
    the counts are not known and are recorded as 0, which the error text says."""
    started = _utc_now()
    model = getattr(client, "model", None) or spec.model
    try:
        reply = client.run(spec, prompt)
        counts = from_sdk_result(reply.result)
    except Exception as e:
        counts, note = None, ""
        if getattr(e, "result", None) is not None:
            try:
                counts = from_sdk_result(e.result)
            except Exception:   # noqa: BLE001  (an unreadable result on a failed call: fall through to 0s)
                counts = None
        if counts is None:
            counts = {**{f: 0 for f in TOKEN_FIELDS}, "num_turns": 0, "cost_usd": None}
            note = " (no SDK usage reported; token counts recorded as 0)"
        usage.record(run_id=run_id, agent=spec.name, model=model, started_at=started, finished_at=_utc_now(),
                     status="error", error=f"{type(e).__name__}: {e}{note}", **counts)
        raise
    usage.record(run_id=run_id, agent=spec.name, model=reply.model or model, started_at=started,
                 finished_at=_utc_now(), **counts)
    return reply


# --- run ----------------------------------------------------------------------------------------------

def _rel(p: Path, root: Path) -> str:
    try:
        return p.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def _write_json(p: Path, obj) -> None:
    p.write_text(json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n",
                 encoding="utf-8")


def _brief_md(body: str, run_id: str, snapshot_run_id: str, as_of: str, dry_run: bool, caveats: list[str]) -> str:
    lines = [f"# BAM daily brief, {as_of}", "",
             f"Agents run `{run_id}` on snapshot `{snapshot_run_id}`. Each [F<id>] is a finding in "
             f"{SECTION_FILE}, checked against its source by the Verifier."]
    if dry_run:
        lines += ["", "Dry run: written from the findings by code, not by a model."]
    lines += ["", body.strip()]
    if caveats:
        lines += ["", "## Caveats", ""] + [f"- {c}" for c in caveats]
    return "\n".join(lines + ["", DISCLAIMER, ""])


def _blocked_md(problems: list[str], attempts: int, run_id: str, as_of: str) -> str:
    lines = [f"# BAM daily brief blocked, {as_of}", "",
             f"Agents run `{run_id}`: the brief failed the Verifier's gate after {attempts} attempt(s) and is not "
             "published. The draft is not kept.", "", "## Problems", ""] + [f"- {p}" for p in problems]
    return "\n".join(lines + ["", DISCLAIMER, ""])


def run_daily(snapshot_run_id: str, *, root: Path = ROOT, db_path: Path | None = None, client=None,
              dry_run: bool = False) -> Path:
    """Run steps 1–6 of the module docstring on ``runs/<snapshot_run_id>/``; return the new run folder.

    ``client`` is anything with ``run(spec, prompt) -> AgentReply`` (tests pass a fake); by default the live
    ``SdkClient``. ``dry_run=True`` uses ``DryRunClient`` and can't be combined with a client. Raises
    ``RunRefusedError`` before writing anything if the snapshot fails ``get_bam_status`` or the run folder
    exists. Any later failure is recorded (findings run ``failed``, reason in the manifest), not raised.
    """
    if dry_run and client is not None:
        raise ValueError("dry_run uses its own fake client; pass one or the other, not both")
    root = Path(root)
    db = Path(db_path) if db_path is not None else root / bam_data.FINDINGS_DB
    started = _utc_now()

    # 1. Start.
    status = bam_data.get_bam_status(snapshot_run_id, root)
    if not status["ok"]:
        raise RunRefusedError(f"Refusing to run: snapshot {snapshot_run_id!r} is not usable: {status['error']}")
    snap, as_of = status["data"], status["as_of"]
    snap_path = root / "runs" / snapshot_run_id / SNAPSHOT_FILE
    snap_sha = _sha256(snap_path)   # the file get_bam_status just hash-checked against its manifest
    run_id = f"agents_{as_of}_{started.strftime('%Y%m%dT%H%M%SZ')}"
    run_dir = root / "runs" / run_id
    if run_dir.exists():
        raise RunRefusedError(f"Refusing to run: {run_dir} exists; runs are never overwritten")
    specs = build_specs()
    store, usage = FindingsStore(db), UsageLog(db)
    try:
        store.start_run(run_id, started_at=started)
    except ValueError as e:
        raise RunRefusedError(f"Refusing to run: {e}") from None
    run_dir.mkdir(parents=False, exist_ok=False)

    caveats = list(status["caveats"])
    brief = {"status": "not written", "attempts": 0, "problems": []}
    verify, prev_id, calendar, failure = None, None, None, None
    brief_model = DRY_RUN_MODEL if dry_run else specs["orchestrator"].model
    try:
        # 2. BAM Tracker (deterministic).
        prev_id, prev = _previous_snapshot(root, as_of, caveats)
        days, calendar = _calendar(root, caveats)
        bam_tracker.record(store, run_id, snap, snapshot_run_id, prev, trading_days=days)

        # 3. Verifier (deterministic).
        verify = verifier.verify_run(store, run_id, root)
        if verify["rejected"]:
            caveats.append(f"The Verifier rejected {verify['rejected']} finding(s) {verify['rejected_ids']}; "
                           "they are left out of the brief.")
        verified = [f for f in store.findings_for_run(run_id) if f["verifier_status"] == "verified"]
        if not verified:
            raise RuntimeError("no verified findings to write a brief from")

        # 4–5. Brief and gate: at most one retry.
        if dry_run:
            client = DryRunClient(verified)
        elif client is None:
            client = SdkClient(root, db)
        spec = specs["orchestrator"]
        first = prompt = brief_prompt(verified, snapshot_run_id, as_of)
        text, problems = "", []
        for attempt in range(1, MAX_ATTEMPTS + 1):
            reply = _call_agent(client, spec, prompt, usage, run_id)
            brief_model = reply.model or brief_model
            text = verifier.strip_disclaimer(reply.text or "")   # the template adds the disclaimer once
            problems = check_brief(text, store, run_id)
            brief.update(attempts=attempt, problems=problems)
            if not problems:
                break
            prompt = retry_prompt(first, text, problems)

        # 6. Write the brief, or the reasons it was blocked.
        if problems:
            brief["status"] = "blocked"
            (run_dir / BLOCKED_FILE).write_text(_blocked_md(problems, brief["attempts"], run_id, as_of),
                                                encoding="utf-8")
        else:
            brief["status"] = "passed"
            (run_dir / BRIEF_FILE).write_text(_brief_md(text, run_id, snapshot_run_id, as_of, dry_run, caveats),
                                              encoding="utf-8")
    except Exception as e:   # noqa: BLE001  (recorded as a failed run; the reason goes in the manifest)
        failure = f"{type(e).__name__}: {e}"

    store.finish_run(run_id, "failed" if failure else "completed")
    section = {"brief": brief, "caveats": caveats, "findings": store.to_snapshot_section(run_id),
               "usage": usage.to_snapshot_section(run_id), "verifier": verify}
    _write_json(run_dir / SECTION_FILE, section)
    manifest = {
        "run_id": run_id, "kind": "bam agents run",
        "command": f"bam agents run --snapshot-run-id {snapshot_run_id}" + (" --dry-run" if dry_run else ""),
        "dry_run": dry_run, "status": "failed" if failure else "completed", "failure_reason": failure,
        "started": started.isoformat(timespec="seconds"), "finished": _utc_now().isoformat(timespec="seconds"),
        "git": _git_state(), "python": sys.version.split()[0], "platform": platform.platform(),
        "snapshot": {"run_id": snapshot_run_id, "as_of": as_of, "path": _rel(snap_path, root),
                     "sha256": snap_sha},
        "previous_snapshot": prev_id, "trading_calendar": calendar, "findings_db": _rel(db, root),
        "models": {a: s.model for a, s in specs.items() if s.enabled}, "brief_model": brief_model,
        "tools": {a: list(s.allowed_tools) for a, s in specs.items() if s.enabled},
        "sdk": {"package": SDK_PACKAGE, "version": sdk_version()},
        "brief": brief, "verifier": verify, "caveats": caveats,
        "outputs": [{"path": p.name, "sha256": _sha256(p)} for p in sorted(run_dir.iterdir()) if p.is_file()],
        "disclaimer": DISCLAIMER,
    }
    _write_json(run_dir / MANIFEST_FILE, manifest)
    return run_dir


def _git_state() -> dict:
    """Git commit and dirty files of the code that ran (``legacy_repro.git_state``), imported here so importing
    this module stays light."""
    from bam.legacy_repro import git_state
    return git_state()
