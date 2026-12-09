# Sink-membership repair — cd06f3be operator receipt

Started clean at exact public `work/cd06f3be-hosted-fresh-replay` HEAD
`1ece547cae95c7f8a08c0a088f73557ca83dcd18`. Run **48221097490** and the
44 + 180 selector delta are ticket-supplied, not independently downloaded here.
No Actions dispatch, push, main/release/held-PR change or credential access.

## Proven cause

Occurrence **462**, `src/pytest_leela/mutant_events.py:19:7`, `Is -> IsNot`,
is the `path is None` guard. The observer at this head used
`evidence_stream(None)` at both baseline entry and actual `pytest.main` entry.
That context manager calls `open_mutant_events(None)`. With the outer per-test
tracer active, tests which never use events now cover line 19 when running
nested baselines/runners. No file is created, but coverage membership changes.
This happens during initial outer tests, **before** baseline and `Shard.resolve`.
All baseline tests passing cannot establish parity of already-collected selectors.

| Observer/diagnostic action | Side effect and correction |
| --- | --- |
| install | patches baseline and InnerSession runner; registers progress; cleanup unchanged |
| baseline isolation | entered target sink under coverage; now ContextVar set/reset only |
| actual runner entry | second sink entry under coverage; now context-only; pytest.main still restored before tests |
| session capture | capture flag/phase plugin set before isolation; actual occurrence/deadline capture unchanged |
| nested pytest/registration | real baseline/control/confirmation and import side effects retained; no registry reset, skipped observer or swallowed errors |
| progress/sampling | hooks and metadata-only thread/phase/stack writes retained; observer is NOT generally side-effect-free |
| contract audit | records real resolver preimage after baseline, returns original digest; unchanged |
| actual event/attempt output | unchanged; explicit sink users still cover guard |

Ticket delta: 114 describe_runner, 33 describe_engine, 14 test_optimize_order,
13 test_runner_deadline, 4 test_order_hints, 2 elsewhere = 180. Nested isolation
explains the distribution without a target invocation. No selector filtering,
plan replacement, production source, schema, deadline or workflow change.
The external branch observer deliberately uses pinned runner private `_stream`:
no new API can be required of untouched pinned source. Missing API raises.

## Causal negative regression

Describe-style test runs real pytest subprocesses, observer off/on, tracing the
exact sink: a real Engine mutation test, unchanged non-idempotent-registration
regression, and explicit sink-user positive control. All three pass both ways.
Before correction observer adds both negative nodes: **1 failed, 8 deselected
in 3.89s**. After correction neither is added; positive stays present and
baseline-start records prove observation is active. Repeated registration still
produces real errors, not kills. Second regression forbids sink entry and checks
nested exception restoration and that the inherited writer isn't closed.
Existing tests retain actual worker capture, ordered selectors, occurrence,
5s deadline, re-entrant pytest and outer-writer restoration.
Final observer tests: **10 passed in 4.60s**.

## Exact local membership evidence

Archived public source `e98ce4b61bf2754c666c08edcdd29998c0fc3008` inside this
checkout, external branch observer, Python **3.13.13**, pytest **9.0.3**, uv
**0.11.19**, locked dev+django dependencies. Sink-only coverage in disjoint
filename batches: **510 passed/77.05s**, **471 passed/75.14s**, **742 passed/38.76s**.
Total **1723 passed**; union at line 19 is **exactly the sealed 44 ordered
selectors**, added `[]`, removed `[]`; see `membership-summary.json` in ZIP.
Not monolithic process parity, full fingerprint verification, original fidelity,
four-mutant verdicts or hosted evidence. Real native resolver remains authority.

## Checks and limitations

Complete suite, no exclusions:
* `tests/leela/describe_*.py`: **1217 passed in 86.78s**.
* `tests/leela/test_*.py`: **298 passed in 56.20s**.
* `tests/test_*.py tests/target`: **265 passed in 79.01s**.
* Total **1780 passed**, including real fingerprint refusal/identity-drift
  controls and bounded deadline replay fixtures.
* mypy: **Success: no issues found in 22 source files**.
* `uv lock --check`, wheel+sdist build and distribution metadata checks: pass.
* `git diff --check`: clean. No configured active commit hooks.

Initial focused run: 9 failed/68 passed; first outer batch: 8 failed/257 passed.
Missing historical objects and shallow blame provenance caused these failures.
Fetched public historical objects, then unshallowed this same branch without
moving HEAD; complete outer batch above then passed all 265 tests with real
guards intact. No workaround. uv catalog refused local 3.13.18; local 3.13.13
is explicitly not substituted into hosted verification.
Monolithic sink diagnostics hit tool ~120s SIGTERM: no completed result claimed.
Background launch produced no evidence. One batch launch lacked `awk`, ran all
selection and hit same limit; Python batch driver replaces it. Raw incomplete
logs retained alongside successful batches. All working files remain in this
checkout under `target/cd06f3be-membership`; receipt ZIP excludes source archive,
environment, tools and caches, includes logs, scripts, exact lists and hashes.

## Operator: existing diagnosis branch only

In normal authorized public clone, import this branch via bundle if necessary.
Do not change credentials, settings, main, release, #94/#98 or required gates.

```sh
# Export from this checkout after commit:
git bundle create /path/to/cd06f3be-sink-membership.bundle \
  refs/heads/work/cd06f3be-hosted-fresh-replay
# In operator's normal markng/pytest-leela clone:
git bundle verify /path/to/cd06f3be-sink-membership.bundle
git fetch /path/to/cd06f3be-sink-membership.bundle \
  refs/heads/work/cd06f3be-hosted-fresh-replay:refs/heads/work/cd06f3be-hosted-fresh-replay
TIP=$(git rev-parse refs/heads/work/cd06f3be-hosted-fresh-replay)
git push origin refs/heads/work/cd06f3be-hosted-fresh-replay
gh run list --repo markng/pytest-leela --workflow fresh-four-diagnosis.yml \
  --branch work/cd06f3be-hosted-fresh-replay --limit 5
# Select NEW run with headSha == $TIP, never historical 48221097490.
RUN_ID=<new-run-id>
gh run view "$RUN_ID" --repo markng/pytest-leela --json headSha,status,conclusion,url
gh run watch "$RUN_ID" --repo markng/pytest-leela --exit-status
gh run download "$RUN_ID" --repo markng/pytest-leela \
  --name fresh-four-diagnosis --dir "fresh-four-diagnosis-$RUN_ID"
```

Unchanged native path: Python **3.13.18**, uv **0.11.19**, untouched pinned source,
immutable input ZIPs, external harness/output, serial/planned-0/planned-1,
**950s outer lane budget**, real `max(2 * sum(test_times) + 1, 5)` deadlines.
No unchanged selector-only preflight rerun. Record run/head/artifact ID and hash.
Require full contract equality (including occurrence 462) before accepting
bounded dispatch. Inspect identities 424/996/131/258, ordered selectors, actual
attempts including confirmations, deadline snapshots and verdicts in each
assigned lane. Retain expected incomplete-full-shard guards; no full-shard
completion receipt allowed. On refusal keep exact differences/partial receipts;
never regenerate plan or relax fingerprint. Follow same run on failure.
**Native hosted verification remains outstanding.**

Evidence: `local-sink-membership.zip`, SHA-256:
`fae3a39445a7669e7b633e4a8fcc843cb5024f171e27ef390bb0b069ef184940`.
