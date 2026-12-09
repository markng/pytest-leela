# Observer repair — release handoff to Bo

Started clean at `work/cd06f3be-hosted-fresh-replay`, exact HEAD
`6c12d2812acdfb6a2d3a2bf48ab90ff753e73c3a`.
Historical run **48205206714**, artifact **16238672752**, 1723 outer passes and
three lanes' two baseline failures are ticket-supplied; not downloaded/reverified
here. No new hosted run was dispatched.

## Isolated before editing

Python 3.13.13, pytest 9.0.3, locked dev+django dependencies:

| Unchanged failing test pair | Result |
| --- | --- |
| Normal | 2 passed, 0.24s |
| Observer/progress only | 2 passed, 0.04s |
| Outer evidence stream only | 2 failed, 0.09s |
| Both | 2 failed, 0.09s |

The active outer ContextVar stream reproduces both failures without the observer.
It inserts `_RunnerPhasePlugin` before `_TimeoutPlugin`, so the unchanged timeout
crash test's `plugins[1].event` raises AttributeError. The stream-reset test restores
the still-active outer writer, making its intentionally inert
`write_attempt(object())` access `object().collector`.
A new pytest-describe test using real `engine.run_baseline` failed with those same
two nodes before the fix: **1 failed, 6 passed in 0.93s**.

## Scoped repair

Only the branch diagnostic `scripts/baseline_observer.py`, new tests, docs and
artifact changed. No library, workflow, main, PR94/98, identity, selector ordering
or deadline changes. Baseline construction/execution clears outer evidence.
The actual runner retains capture flag, phase plugin, occurrence and deadline
snapshot; only executing tests see a cleared stream. pytest.main is restored
before tests execute, preserving normal re-entrant calls/mocks. Nested sessions
do not replace the observed actual runner. Sampling now includes actual runner
thread ID, phase, node and metadata-only stack, not just the main-thread stack.
Cleanup restores both patched entry points. Single-lane diagnostic only.

Regression coverage runs both unchanged tests in baseline and mutant sessions,
checks survival, exact ordered selectors, unchanged 5s deadline, one occurrence
424 attempt, actual worker-thread capture and outer context/entry-point reset.

## Validation and artifact

`local-observer-repair.zip`, SHA-256:
`5628341476fef25f82f856614bb5bbeeb1baf175c6fb190774351c6c2901a6c1`

Contains results.json, reproducer, isolation/red/green/suite logs, real fixture
lane receipts/selections/attempts/stacks, fingerprint-rejection controls, and
partial pinned-source replay. Commands used `target/env/bin/python -m pytest`,
locked extras and uv 0.11.19:

* `-q tests/test_baseline_observer.py`: **8 passed in 1.04s**.
* Six focused diagnostic files: **57 passed in 67.97s** (filenames in README/tests).
* `tests/leela/describe_runner.py tests/leela/test_runner_evidence.py`:
  **237 passed in 25.62s**.
* Complete suite in batches: `tests/leela/describe_*.py` **1217 passed in 87.82s**;
  `tests/leela/test_*.py` **298 passed in 58.24s**;
  `tests/test_*.py tests/target` **245 passed in 69.18s**. Total **1760 passed**.
* Retained real fixture replays: **2 passed in 20.92s**, using
  `--basetemp=/tmp/cd06f3be-fixture`. Ordinary serial/planned-0/planned-1 observed
  IDs [0,1]/[0]/[1]. Timeout fixture observed [1]/[]/[1]; both assigned attempts
  timed out with deadline snapshots and unchanged 5.0s deadlines. Every lane
  retained its real incomplete-full-shard guard, no completion receipt.

Retained limitations, not hidden:
* Monolithic suite: tool SIGTERM near 120s at 77%; replaced with complete batches.
* Fixture `--basetemp` inside `/work`: **2 failed in 2.17s**. Child pytest selected
  ancestor `/work` rootdir, produced repo-relative nodeids, and baseline exited
  USAGE_ERROR before replay. External-temp control passed. Library unchanged.

## Actual four-mutant replay: PARTIAL, NOT PARITY

Ran the actual fresh driver against detached clean source
`e98ce4b61bf2754c666c08edcdd29998c0fc3008`, external harness/output, both staged
sealed inputs verified, mapping 423/980/131/257 -> 424/996/131/258 unchanged:

```python
from scripts.fresh_hosted_diagnosis import run
run('/work/target/source', '/work/diagnostics/cd06f3be',
    '/work/target/cd06f3be/local-replay', require_hosted=False)
```

This explicit local mode does not change the hosted guard. uv's available catalog
did not offer Python 3.13.18; local Python is **3.13.13**. Serial collected **1723**
tests, then repo_command returned **SIGTERM** near 120s during the initial outer
suite (last setup at 118.611s). Configured outer budget stayed **950s**.
No baseline-start, selection, attempt, verdict or execution receipt was produced.
Planned lanes were not reached. `local-replay/diagnosis.partial.json` records
missing evidence and interruption. This proves neither a new baseline failure nor
four-mutant success. The hosted rerun remains necessary.

## Bo: normal authenticated GitHub release only

In the existing authorized public `markng/pytest-leela` clone, import the updated
branch from this checkout/bundle. Do not change credentials, settings, access,
main, PR94/98 or required gates.

```sh
# Export from this checkout after commit, if transferring via bundle:
git bundle create /path/to/cd06f3be-observer-repair.bundle \
  refs/heads/work/cd06f3be-hosted-fresh-replay
# In Bo's normal clone:
git bundle verify /path/to/cd06f3be-observer-repair.bundle
git fetch /path/to/cd06f3be-observer-repair.bundle \
  refs/heads/work/cd06f3be-hosted-fresh-replay:refs/heads/work/cd06f3be-hosted-fresh-replay
TIP=$(git rev-parse refs/heads/work/cd06f3be-hosted-fresh-replay)
git push origin refs/heads/work/cd06f3be-hosted-fresh-replay
gh run list --repo markng/pytest-leela --workflow fresh-four-diagnosis.yml \
  --branch work/cd06f3be-hosted-fresh-replay --limit 5
# Select NEW run with headSha == $TIP, not historical run 48205206714.
RUN_ID=<new-run-id>
gh run view "$RUN_ID" --repo markng/pytest-leela --json headSha,status,conclusion,url
gh run watch "$RUN_ID" --repo markng/pytest-leela --exit-status
gh run download "$RUN_ID" --repo markng/pytest-leela \
  --name fresh-four-diagnosis --dir "fresh-four-diagnosis-$RUN_ID"
```

Record that run ID, head SHA, conclusion, artifact ID/hash and diagnosis.json.
Follow the **same** run on failure, not a silently substituted run. Inspect all
three receipts, four identities, actual ordered selectors, attempt deadlines,
deadline thread/phase snapshots, comparisons and no full-shard receipt. Expected
nonzero full-shard guards are normal for this bounded diagnostic. Even success
is not original predecessor parity or full-shard completion. If setup refuses
Python 3.13.18, report it rather than changing versions. Retain the exact lane,
reason and partial artifact for any remaining failure.
