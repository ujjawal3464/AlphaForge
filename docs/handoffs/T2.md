# Handoff T2 — GitHub Actions: fast suite on every push

Branch `t2-ci`, cut from `main` at `b4bc761`. Files touched: `.github/workflows/tests.yml`, `docs/handoff_T2.md`.

## What changed

New workflow `.github/workflows/tests.yml` (name `tests`, job `fast-suite`):

| Item | Setting |
|---|---|
| Triggers | `push` to any branch (`"**"`); `pull_request` to `main` |
| Runner | `ubuntu-latest`, `timeout-minutes: 30` |
| Python | 3.12 via `actions/setup-python`, `cache: pip`, `cache-dependency-path: requirements.txt` |
| Install | `python -m pip install -r requirements.txt` (the only network step) |
| Command | `python -m pytest -p no:cacheprovider -m "not golden" -q` |
| Permissions | `contents: read`; checkout uses `persist-credentials: false` so no token is left in `.git/config` |
| Secrets | none referenced; no Kite, no API keys |
| Cancellation | `concurrency` group `tests-<workflow>-<PR number or ref>`, `cancel-in-progress: true` |

Pinned actions (SHAs read with `git ls-remote --tags` on 4 Nov 2026; both are lightweight tags, so the SHA is the
commit):

| Action | SHA | Version |
|---|---|---|
| `actions/checkout` | `3d3c42e5aac5ba805825da76410c181273ba90b1` | v7.0.1 (same commit as `v7`) |
| `actions/setup-python` | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` | v7.1.0 (same commit as `v7`) |

`runs/` is created by `tests/conftest.py`; golden tests are deselected by `-m "not golden"` and would skip anyway
without `data/raw/legacy`, which is not in Git and is not uploaded.

## What was checked

- YAML parses (`python -c "import yaml; yaml.safe_load(open('.github/workflows/tests.yml'))"`).
- Both pinned SHAs' `action.yml` read at that commit: the inputs used (`python-version`, `cache`,
  `cache-dependency-path`, `persist-credentials`) exist.
- Same command in a clean Python 3.12.3 venv with `pip install -r requirements.txt` (mirrors CI):
  `python -m pytest -p no:cacheprovider -m "not golden" -q` → **1069 passed, 200 deselected, 1 xfailed in 47.46 s**.
  The xfail is the known A10 close-fill guard gap (`test_close_fill_with_no_close_that_day_is_not_filled`).
- No test fails on `main` without this change.
- **First CI run, green:** [run 41936202957](https://github.com/ujjawal3464/AlphaForge/actions/runs/41936202957)
  on commit `5e00732` (push to `t2-ci`), conclusion `success`. Job `fast-suite` took 1 min 32 s in total: install
  16 s (cold pip cache), fast suite 64 s. Every step succeeded.

## What wasn't checked

- The cache hit on the second run, and cancellation of a superseded run, were not watched closely; the config is
  standard, and the commit that adds this note starts a second run.
- Windows/3.13 is the owner's local setup; CI uses 3.12 as the task asks. Both pass the fast suite.

## Open questions for the owner

- Dependabot (or similar) for the pinned action SHAs? Not added: outside this task's files.
- Should `main` require this check (branch protection)? That is a GitHub setting, not a file.

## Local session: verify

No real-data step is needed. After merging, confirm in GitHub → Actions that `tests` is green on `main`. Optional
local re-run of the same command (Windows):

```
cd "D:\AlphaForge"
python -m pytest -p no:cacheprovider -m "not golden" -q
```

Research only, not investment advice. Past results don't predict future returns.
