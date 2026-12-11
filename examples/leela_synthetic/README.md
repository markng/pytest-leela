# Synthetic stdio MCP producer (Pith 1b071f43)

Isolated, opt-in proof using Leela's incremental JSONL v2 writer and SDK stdio
resources/subscriptions. **Not a production MCP or watcher architecture.** No
changes to `src/`, pytest CLI/defaults, dependencies, lockfile, release or CI.
The separate watcher (#57) and read-only MCP (#114) are not merged. The fixed
fixture/probe originated in the independent proof bundle preserved in #114
(`de55f01`); this version adds progress and stream checks.

Canonical guidance: `../../AGENTS.md` and `../../docs/reports.md`. All new/touched
and generated tests must use pytest-describe (`describe_*` / `it_*`), retain
assertions and have actual collection verified. Pass this convention to
contributors, replay operators and publication handoffs.

## Verify (Python 3.12+, repository root)

```sh
python -m pip install -e '.[dev,django]' 'mcp==1.30.0'
python -m pytest --collect-only -q tests/leela/describe_synthetic_mcp.py
python -m pytest -q tests/leela/describe_synthetic_mcp.py
```

Require **28 passed**, including the real SDK test, not a skipped live test.
MCP is an explicitly installed example dependency, not a package dependency.
Run from source; this is not an installed package API.

The client initializes, lists/subscribes to `leela://synthetic/live`, receives
invalidations and reads JSON snapshots. A fixed, real pytest command runs three
assignment mutants in a new committed synthetic Git checkout:

1. An exercised value without an assertion survives.
2. A mutation-dependent 0.3-second sleep precedes a real assertion kill; a local
   marker confirms the assertion path and the verdict must be `killed`.
3. A barrier holds the last mutant until the client verifies **exactly survivor
   plus slow kill**, with scope, file/operator and runner wall time.

The client releases the barrier, checks three completions and pytest exit 1.
A bounded guard is not a slow-kill signal. The test fails if mutant 3 finishes
early. Unit checks cover fast kills, timeouts, errors, obsolete revisions/runs,
supersession, partial UTF-8/JSON, conflicting duplicates and private extensions.

## Contract and deliberate limits

- Identity: `(resolved checkout, HEAD revision, UUID run, mutant_id)`. Fixed
  files must match HEAD. One immutable generation per connection; **no durable
  same-run resume**. Reconnect requires a fresh prepared checkout/new identity;
  used checkouts fail closed. Resubscription retains the same identity.
- Notifications invalidate resources, not exactly-once events. Reads are
  cumulative snapshots; deduplicate on the whole scoped key. The test checks
  repeated-read/resubscribe dedup and a new connection reusing mutant integers
  under a different identity. No stale JSONL is reused.
- `signal=slow_kill` annotates completed `killed` rows at/above the positive
  finite soft threshold (default .1s), never timeout/error. It does not rewrite
  verdicts or imply a deadline, SLA or CPU measurement. Generic v2 cannot prove
  assertion evidence; this fixed fixture separately verifies the assertion path.
  Do not generalize to arbitrary project kills without explicit evidence.
- Progress: `idle`, `running`, `process-exited` (exit 0/1), `failed` (other exit or
  truncated final output). Supersession invalidates the projection and rejects
  late rows. There is **no edit watcher**: supersession is a tested seam, not an
  automatic revision-change detector. Disconnect terminates the child.
- `completion_verified` is always false, even on exit 0. Exit 1 can mean survivors
  or errors; inspect verdicts/logs. Decoder exceptions fail reads with a fixed
  diagnostic. Partial lines wait; final output is drained before exit reporting.
- Wire metadata is whitelisted. No source text, test names, exception bodies,
  environment or credentials. All fixture data is synthetic. Stdio only: no
  listener, tools, prompts, resource templates or arbitrary commands/paths.
  Unknown URIs fail. Subscribe starts only the fixed pytest command, with only
  Leela and pytest-describe enabled. Logs stay local, stdout stays protocol.
- Trusted disposable local fixture only, **not a hostile-code sandbox**.

## Optional manual launch (repository root)

```sh
python -m examples.leela_synthetic.probe prepare /tmp/leela-synthetic-unique
python -m examples.leela_synthetic.probe serve /tmp/leela-synthetic-unique
```

Attach a stdio client to the second command. After reading the first two results
and verifying `blocked`, a local harness (not an MCP command) creates `release`
in that checkout. Prefer the automated bounded test with cleanup.
