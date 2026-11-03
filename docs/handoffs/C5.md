# Handoff C5 — Verifier: deterministic checks of findings

Branch `c5-verifier`, cut from `main` at `26a8b5a`. Cloud session, 3 Nov 2026.

## What changed

| File | Change |
|---|---|
| `src/bam/agents/verifier.py` | New. `verify_run`, `brief_numbers_supported` and their helpers (`banned_words_in`, `split_sentences`, `number_matches`). |
| `tests/unit/test_verifier.py` | New. 39 fast tests on two real snapshot folders written by `cli.snapshot` from the synthetic market. |
| `docs/handoff_C5.md` | This file. |

Nothing else was touched. `sources.py`, `findings.py`, engine code, rules and `requirements.txt` are unchanged. No new dependencies; standard library only (`hashlib`, `json`, `re`, `decimal`).

## Rules: `verify_run(store, run_id, root=ROOT) -> dict`

It looks at each `pending` finding of `run_id`, in id order. Findings that are already verified or rejected are not looked at again. Findings of other runs are never touched. Its only write is `store.set_verifier_status(..., agent="verifier")`. It reads only below `root/runs`. It does no network calls and no Kite calls.

1. **Wording (every finding, whatever its source).** `BANNED_WORDS = ("buy", "sell", "recommend", "target price", "should", "accumulate", "exit")`. Matching is case-insensitive and whole-word: a word or phrase must not touch a letter or digit on either side, and the space in "target price" may be any run of whitespace. So "Buyback", "exiting" and "reselling" pass.
2. **Snapshot source** (`parse_snapshot_source_url` returns `(run_id, pointer)`). Checks, in order:
   - `runs/<id>/snapshot.json` exists.
   - `manifest.json` has exactly one `outputs` entry with `path == "snapshot.json"`, and its `sha256` equals the file's SHA-256.
   - The pointer resolves.
   - `finding.value == canonical_value(resolved)`. This is an exact text comparison with no rounding.
   - `finding.as_of == snapshot["as_of"]`.

   If the file or hash check fails, the file is not parsed and the later checks don't run. Each snapshot folder is loaded and hashed once per call.
3. **Any other source.** If nothing above failed, the finding stays `pending` and is counted in `needs_source_check`. A web finding with banned wording is still rejected.
4. If any check fails, the finding is `rejected`. The note joins every failed check with `"; "`, wording first.

**Return value:** `{"verified": n, "rejected": n, "needs_source_check": n, "rejected_ids": [ids ascending]}`. It counts only the findings looked at in this call, so a second call returns zeros except for `needs_source_check`, and the table is byte-for-byte unchanged (tested).

### Note texts (exact)

| Outcome | Note |
|---|---|
| verified | `matches <source_url>` |
| banned word | `banned wording: '<word>'` |
| file missing | `file missing: runs/<id>/snapshot.json` |
| run id escapes runs/ (defensive; `sources` already refuses it) | `file missing: runs/<id>/snapshot.json is not a folder under runs/` |
| no manifest, unreadable, or no single `snapshot.json` entry | `hash mismatch: runs/<id>/manifest.json is missing, unreadable or has no snapshot.json entry in outputs` |
| hash differs | `hash mismatch: runs/<id>/snapshot.json has SHA-256 <got>, manifest.json says <want>` |
| hash matches but the file isn't JSON | `file unreadable: runs/<id>/snapshot.json is not valid JSON (<error>)` |
| pointer missing | `pointer missing: <PointerError text>`, e.g. `pointer missing: '/breadth/no_such_key': no key 'no_such_key'` |
| value differs | `value differs: finding has <repr of finding value>, <source_url> has <repr of canonical value>` |
| as_of differs | `as_of differs: finding has '<finding as_of>', runs/<id>/snapshot.json has '<snapshot as_of>'` |
| snapshot-shaped URL with a bad run id or pointer, e.g. `runs/../snapshot.json#/x` | `bad source: '<url>' has the snapshot form but is invalid (<error>)` |

## Rules: `brief_numbers_supported(brief_text, store, run_id) -> list[str]`

An empty list means the brief passes.

- **Sentences.** The text is split after `.`, `!` or `?` when white space follows, and at every line break. Blank pieces are dropped and sentences are numbered from 1. A decimal point such as `29.56` never splits, because no space follows it.
- **Citations.** `[F<id>]`, one id per bracket; `[F1][F2]` works, but `[F1, F2]` is not recognised. In each sentence, every cited id must:
  - exist (`cites F<id>, which does not exist`)
  - belong to `run_id` (`cites F<id>, which belongs to run '<other>', not '<run_id>'`)
  - be verified (`cites F<id>, which is <pending|rejected>, not verified`)
- **Exempt text.** These are removed before numbers are read, in this order and nothing else (`EXEMPT`):
  1. citations `[F<id>]`
  2. ISO dates `YYYY-MM-DD`
  3. rank phrases `top N` / `top-N` / `topN`
  4. index names `Nifty N` / `NiftyN` / `Nifty-N` (any case)
  5. the frozen rule constant `50% gate` or `50% breadth gate`
  6. ordinals `1st`, `2nd`, `3rd`, `10th` …
- **What counts as a number.** An optional sign (`+`, `-` or Unicode `−`), digits with optional thousands commas, optional decimals, and an optional `%` (a space before `%` is allowed).
  - On the left, the number must not touch a letter, digit, `_` or `.`.
  - On the right, it must not be followed by a digit, an upper-case letter or `_`. So a ticker like `360ONE` is not a number, but `20.44pp` is.
- **Matching.** Only the values of verified, same-run findings cited in the same sentence count. A number shown with `d` decimals matches a finding whose `value` parses as a finite decimal `v` if either:
  - `v` rounded to `d` decimals equals it, or
  - it is shown with `%`, `0 ≤ v ≤ 1`, and `v × 100` rounded to `d` decimals equals it.

  Rounding accepts half-up or half-even on the exact decimal text, or Python's float formatting, so `0.125` may be shown as `0.12` or `0.13`. Coarser rounding passes (`50.617…%` → `51%`); a wrong digit fails. Signs are compared as shown: `20.44` does **not** match `-20.44`. Thousands commas are ignored. Text values (`"true"`, `"null"`, symbols, lists) never match a number.
- **Problems.**
  - `sentence <n>: <numbers> has no [F<id>] citation`: one problem per sentence that has numbers but no citation.
  - `sentence <n>: <number> does not match any verified finding cited in it (F<a>, F<b>)`: one problem per number that doesn't match.

## What was checked

- `python -m pytest -p no:cacheprovider tests/unit/test_verifier.py -q` → **39 passed** in 1.3 s.
- `python -m pytest -p no:cacheprovider -m "not golden" -q` → **657 passed, 187 deselected, 1 xfailed** in 44.7 s. The xfail is the known A10 guard gap already on `main`.
- **Test fixtures.** The tests use two real snapshot folders written by `cli.snapshot`, with the same fake-root setup as `tests/unit/test_snapshot.py`:
  - `snapA`: 2016-02-29, a review date
  - `snapB`: 2016-03-08, not a review date
- **Tests cover:**
  - correct findings verified across 11 pointers in both snapshots, plus the whole-document pointer
  - every note in the table above, plus a value copied from snapB but cited to snapA
  - a tampered file where the JSON is the same but the bytes differ (fails the hash)
  - all seven banned words, with case and spacing variants, and whole-word negatives
  - a web finding staying pending, and other runs untouched
  - a second run changing nothing
  - nothing under `root` changing (hashes compared before and after)
  - deterministic output across two fresh stores
  - the brief checker: a good brief, an uncited number, a citation in another sentence, wrong rounding, a fraction shown without `%`, a flipped sign, unverified and rejected citations, a citation from another run, a missing id, the exempt text and the matching rules

## What wasn't checked, and why

- **Real data.** `data/raw/legacy/` isn't in the cloud and no real `runs/` folders exist, so the verifier has not been run against a real `bam snapshot` output. There is no golden test, because the task didn't ask for one and the logic doesn't depend on the data.
- **C4 integration.** C4 (`bam_tracker.py`) is being built in parallel. Its findings have not been fed through `verify_run`. Its own claims, e.g. "below the 50% gate by 20.44 points", would verify because claims are only checked for wording. The local session should run the combination (commands below).
- **Web-source checks.** Left for the LLM step in C7, as the task says.

## Open questions for the owner

1. **Banned-word list is duplicated.** C4 and C5 each define the list, because they were built in parallel. After both merge, should one import the other, or should the list move to a shared module (e.g. `sources.py` or `findings.py`)? That needs a change outside both tasks' files.
2. **Inflections aren't caught.** Whole-word matching, as specified, misses "buying", "selling", "exits", "recommended" and "should've". Should the list cover these forms too?
3. **Sign and magnitude.** "20.44 points below the gate" does not match a finding value of `-20.4389…`. A brief must either show the sign (`-20.44 pp`) or cite a finding that stores the magnitude. Is that the wanted rule, or should an unsigned number match `|v|`?
4. **`50% gate` exemption.** The phrase is exempt as a frozen rule constant, so briefs needn't cite `/breadth/gate`. Should rule constants instead be cited like any other number? Should other constants (200-session history, top 10 of momentum and alpha) be exempt too? Only `top N` is exempt today.
5. **Multiple ids in one bracket.** `[F1, F2]` isn't recognised as a citation, so the numbers in that sentence count as uncited. Should it be allowed?

## Windows commands for the local session (real data)

Run from the repo root on the owner's PC, after merging C4 as well.

```bat
git fetch origin c5-verifier
git checkout c5-verifier
.venv\Scripts\python -m pytest -p no:cacheprovider -m "not golden" -q
.venv\Scripts\python -m pytest -p no:cacheprovider tests\unit\test_verifier.py -q
```

Then run a real snapshot and verify findings against it, using a scratch database rather than `data/findings.db`:

```bat
.venv\Scripts\python src\bam\cli.py snapshot --as-of 2026-10-30 --run-id c5check
.venv\Scripts\python -c "import sys; sys.path.insert(0,'src'); import json, tempfile, pathlib; from datetime import datetime, timezone; from bam.agents.findings import FindingsStore; from bam.agents.sources import *; from bam.agents import verifier as vf; snap=json.loads(pathlib.Path('runs/c5check/snapshot.json').read_text(encoding='utf-8')); s=FindingsStore(pathlib.Path(tempfile.mkdtemp())/'f.db'); s.start_run('t'); [s.add_finding(run_id='t', agent='bam_tracker', subject_type='topic', subject='BAM', claim='check '+p, source_url=snapshot_source_url('c5check', p), source_name=SNAPSHOT_SOURCE_NAME, as_of=snap['as_of'], value=canonical_value(resolve_pointer(snap, p))) for p in ['/breadth/value','/breadth/distance_to_gate_pp','/candidates','/next_review_date','/bam_state/state']]; print(vf.verify_run(s, 't'))"
```

Expected output: `{'verified': 5, 'rejected': 0, 'needs_source_check': 0, 'rejected_ids': []}`. If C4 has been merged, also run `bam_tracker.record(...)` on the same snapshot and then `verify_run`. Every finding should come back verified.

Research only, not investment advice. Past results don't predict future returns.
