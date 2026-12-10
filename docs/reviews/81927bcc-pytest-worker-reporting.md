# Ticket 81927bcc-0c12-443c-bd33-2e0ce4980f5a / PR #109

## Scope and approval

User-approved design scope only: official pytest/xdist hooks, unknown concurrency
for unobservable nested execution, and removal of the temporary `pytest.main`
replacement. This is **not merge approval** or evidence that CI is green.
No execution policy, release version, release workflow, or PR #111 changes.

Canonical branch: `worker/81927bcc-pytest-worker-reporting`.
Merged current `origin/main` (`6f66730`) without rebasing/force-pushing.

## Implementation

- Keep Leela's serial mutation parallelism separate from observed pytest workers.
- Observe in-process protocols with `pytest_runtest_protocol`; observe live ready
  xdist nodes with optional `pytest_testnodeready` / `pytest_testnodedown` hooks.
  The latter measures live workers, not overlapping test bodies. Duplicate ready
  events, node death, and replacement do not inflate the peak.
- Requested `-n` remains configuration only, even when no nodes start.
- Never replace `pytest.main`. Nested sessions without the probe cannot be
  detected reliably through these hooks. Therefore even a numeric observed peak
  explicitly says **nested execution unknown**; it is not a verified total.
- Preserve conservative unknown reporting for third-party dispatch hooks.
- Add pytest-xdist to dev extras and refresh the lockfile so real worker tests
  run in CI, rather than always skipping for a missing optional test dependency.
- New/touched tests and generated fixtures follow pytest-describe: `describe_*`
  groups and `it_*` examples. Preserve this convention in downstream replay.

## Local verification

- Python 3.13.13 / pytest 9.2: focused reporting CLI/hooks suite **20 passed**.
- Python 3.14.5 / pytest 9.2: focused suite **20 passed**.
- Python 3.12.13 / pytest 7.0.0: focused suite **20 passed**, with CI's warning
  filters (old assertion-rewriter warnings can still appear in nested runs).
- Full Python 3.13 suite split by paths: 1,609 passed / 5 skipped in the main
  batch, 28 passed in excluded conformance/order files, 185 target tests, 3 docs
  tests. The subsequently added nested-xdist parametrization passes in focused
  tests above. A first single-process full run hit the command time limit;
  split batches completed successfully.
- Full Python 3.14 suite split by file list: **1,826 passed, 5 skipped**.
- User entry point exercised by subprocess CLI tests, including no work, serial
  mutation with max-cores=4, JSONL counts, custom dispatch, and nested pytest
  with and without two xdist workers. Actual ready/down hooks are also tested
  with a real two-worker xdist session.
- `python -m pytest --leela --target src/pytest_leela/concurrency.py
  tests/leela/describe_concurrency_reporting.py --leela-jsonl <new-path>`:
  **11/11 mutants killed** on both Python 3.13 and 3.14.
- `python -m mypy`: clean (23 source files); `uv lock --check`: clean;
  `git diff --check`: clean.

## Hosted failures and remaining verification

Inspected public jobs and check annotations for run **48298989783**:

- 3.13 job **148285902355**: mutation self-check failed, exit 123.
- 3.14 job **148285902779**: mutation self-check failed, exit 123.
- Ordinary tests, lint, typing, pytest-floor, and lockfile jobs/steps passed.

The job-log REST download returns HTTP 403 (admin rights required); the public
per-step log endpoint returns Not Found. Public annotations contain no underlying
assertion, mutant, or traceback. Exit 123 is xargs' aggregate status, not a root
cause. No specific hosted failure can honestly be attributed/fixed from this
information. The local focused self-mutation succeeds, but the **full hosted
self-mutation remains unverified**. Obtain authenticated logs, fix any failure
attributable to #109, and rerun hosted checks before considering merge.

## Publication / ticket ownership blocker

This checkout exposes no Pith client or authenticated public publisher. A
noninteractive `git push --dry-run` fails because HTTPS authentication is absent.
No credentials were exported or requested. Remote ticket ownership, remote
approval/status updates, and PR publication could not be performed here.

An incremental Git bundle plus SHA-256 checksum is preserved under
`target/publication/` for operator publication on the **same canonical branch**.
The bundle includes the main merge and reporting increment, with existing PR
head `d43b098` as prerequisite. Verify the checksum and `git bundle verify`, fetch
it, check ancestry, and publish by a normal fast-forward push, never force-push.
Keep PR #109 ready for review, not merged; do not change release #111.
