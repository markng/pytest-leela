# Ticket 7d89e4d6: eight-survivor follow-up

Exact parent: `a4a96be5e318e7529278271295c6c500993432db`, PR #114.
Earlier `7d89e4d6-followup.md` and `7d89e4d6-receipts.txt` remain historical,
unchanged receipts. This note supersedes their pending expression mapping.

## Hosted input and actual main

User-supplied hosted run `48469864884`: both Python versions pass 1907 tests;
self-check reports 1449/1457 and the same eight survivors. The mcp.py import
error is resolved. Those results are input, not a new local gate pass.

`git ls-remote https://github.com/markng/pytest-leela.git` was checked before
and after validation, restricted to refs/heads/main and refs/pull/114/head:

- actual main: `bd50c589ee904124c699973019c6230c01cd6ff0`
- exact PR head: `a4a96be5e318e7529278271295c6c500993432db`

The local main object matches the remote SHA. Comparing main..a4a96be for
`src/pytest_leela/runner.py` and `src/pytest_leela/shard.py` proves:

- runner's `assertion_backed=bool(collector.assertion_failures) and not
  self.timed_out.is_set() and self.error() is None` is added by this PR;
- shard's optional assertion_backed validation (including its nested `or`
  and `is not True`) is also added by this PR.

These five sites are **not already present on actual main**. They are coverage
gaps in PR-added behavior, not evidence that main's gate regressed.
No production changes are necessary to kill these eight mutants.

## Controls and independent exact replays

All new tests use pytest-describe. `describe_mcp.py` adds missing-journal,
known/unknown invalidation state, and exit-code type/value controls, preserving
unknown/completion-unverified behavior and private-output assertions.
`describe_assertion_evidence.py` checks normal assertion kills, non-assertion
failures, timeout-after-failure, and runner error uncertainty; shard controls
check evidence identity (`True`, not `1`), schema, and verdict independently,
including valid legacy/missing-evidence rows and unchanged input bytes.

Runner classification uses completed attempt state and fixed elapsed time;
no sleep, real timer, subprocess deadline, or fake clock is necessary.
Existing real runner, receipt, stdio and privacy integration tests still run.
No public contract, source logic, workflow, scoring, or gate changed.

From repo root with locked dev Python:
`python docs/validation/7d89e4d6-replay.py`.
The script selects unique actual Leela mutation points by line/type/operator,
uses Leela's apply_mutation, records expression/column and source SHA-256,
and starts a fresh focused pytest process per mutant. Each exits 1 with
ordinary call-test failures, including an assertion failure or DID NOT RAISE,
and zero collection/setup errors. Every source is restored byte-for-byte in
finally; no INTERNALERROR or mere nonzero exit is counted as a kill.
Exact results: `7d89e4d6-eight-replays.json`. These are local replays, not a
claim of hosted scoring or numeric mutant-ID attribution.

## Validation and delivery

Python 3.13.18 and uv 0.13.13 restored under `/work/.delivery-runtime` because
standard /opt runtime links are unavailable. No mount changes. Dependencies
installed with `uv sync --locked --extra dev --extra django`; lockfile unchanged.

- Focused original sources: **82 passed**.
- Full collection: **1938 tests** (23 additional examples).
- Full ordinary suite, three disjoint file groups: **1930 passed, 8 skipped**.
- mypy: success, 25 source files.
- Eight independent mutant replays: all killed by ordinary tests.
- Source and workflow diff against parent: empty. Whitespace checks pass.

Group manifests and command summaries: `7d89e4d6-eight-receipts.txt`.
The hour-long full self-check was intentionally not repeated locally.

Origin still names the unavailable input bundle, not a writable hosted remote.
No push or hosted job was launched from this checkout; the controller should
apply the delivery bundle to **existing PR #114**, push normally (no force),
and let the unchanged hosted workflow run. A new hosted pass is still pending;
do not call the whole ticket/gate complete on local evidence alone. No merge,
default-branch change, release, or publication was performed. Preserve this
bundle and receipts. Keep pytest-describe conventions for downstream/replayed
and generated tests before publication.
