# Synthetic producer: local MCP live-feedback probe

This is an isolated, opt-in experiment, **not an independent production
architecture decision**. It owns only this directory and
`tests/leela/describe_synthetic_mcp.py`. Do not merge a second watcher architecture
without a decision with the #57 owner. No watcher, line-selection, project Pi,
packaging/version, lockfile, release 0.26.1, or traditional CI changes are needed.
All new tests, including the generated fixture, use pytest-describe.

## Run the actual client verification

Use Python >=3.12. From the repository root, in a disposable virtual environment:

```sh
python -m pip install -e '.[dev]' 'mcp==1.30.0'
python -m pytest tests/leela/describe_synthetic_mcp.py --collect-only -q
python -m pytest tests/leela/describe_synthetic_mcp.py -q
```

The MCP SDK is deliberately **not** a pytest-leela dependency. Without it only the
live SDK example is skipped; projection tests still run. Publication verification
must install it and require **13 passed**, not a skipped live test.

For released-artifact verification, install `pytest-leela==0.26.0`,
`pytest-describe`, and `mcp==1.30.0` in a separate environment, then run:

```sh
python -m pytest -o pythonpath=. tests/leela/describe_synthetic_mcp.py -q
```

The `pythonpath` override prevents this repository's `src/` from shadowing the
installed release. Both variants were actually exercised, not just mocked.

The client creates and commits one synthetic checkout. It starts the SDK stdio
server, initializes MCP, lists and subscribes to `leela://synthetic/live`, receives
resource-updated notifications, and reads typed-identity JSON snapshots. The
producer is a real fixed pytest invocation using released `--leela-jsonl` v2,
not fabricated JSONL. It contains three assignment mutants:

1. An exercised but unasserted value really survives.
2. A mutation-dependent 0.3-second sleep precedes an actual assertion failure.
   A marker confirms the assertion path; JSONL must report `killed`, not timeout.
3. A barrier holds the last mutant open until the client has verified both first
   results, then the client releases it and checks the third completion.

The barrier has a 30-second fixture guard; Leela's own deadline may fire sooner.
Neither is a slow-kill signal. The bounded client fails rather than claiming
success if the final mutant finishes early or the guard/deadline is reached.

## Semantics and boundaries

- Stable identity is `(resolved checkout, git HEAD revision, UUID run, mutant_id)`.
  The checkout starts fresh, source bytes must match the fixed fixture and HEAD,
  and one server owns one immutable generation. No cached prior JSONL is reused.
- `verdict` remains the schema-v2 verdict. `signal=slow_kill` is a separate soft
  annotation **only** for completed `killed` records with elapsed wall time at
  least `soft_time_threshold_seconds` (default 0.1). This is not a timeout,
  performance SLA, hanging-test detector, or proof of CPU cost. Process and test
  setup contribute to elapsed time. Host load can change classifications.
- Survivors, errors, timeouts, fast kills and obsolete generations cannot become
  slow kills. The fixture's second kill has deliberate delay and assertion-path
  evidence. JSONL has no killing-test identity; none is inferred or exposed.
- Metadata is identity, source location/module, original/replacement operator,
  verdict and elapsed time, plus the explicit soft annotation/threshold. No
  source text, test names, error bodies or environment is served.
- Dedup is per mutant within the immutable generation. Incomplete JSONL lines
  are buffered. Notifications are invalidations; read returns the current
  snapshot. Resubscription does not replay notifications. A new stdio connection
  uses a fresh prepared checkout/run and starts empty; reusing a used checkout
  fails closed rather than emitting stale events.
- Only stdio transport is instantiated. There is no HTTP/public listener, tool
  endpoint, arbitrary command interface, resource template or path parameter.
  Unknown resource URIs (including traversal-shaped URIs) fail. Source paths
  from JSONL are validated against the single target and never opened.
- Producer arguments are fixed. Its environment is reduced to PATH/LANG and
  explicit pytest plugin settings: only Leela and pytest-describe are enabled.
  No provider calls, credentials, or credential changes are involved.
- This is a trusted disposable local fixture, **not a hostile-code sandbox**.
  Do not point it at user projects or allow another user to modify its checkout.
  SDK/pytest diagnostics stay on stderr or in the local producer log, not stdio
  protocol output. Disconnect terminates the producer; errors surface on reads.

## Optional manual launch

From the repository root (choose a nonexistent checkout path):

```sh
python -m examples.leela_synthetic.probe prepare /tmp/leela-synthetic-unique
python -m examples.leela_synthetic.probe serve /tmp/leela-synthetic-unique
```

Attach a stdio MCP client to the second command; subscribing starts the producer.
After reading both early results and checking `blocked` exists, the local test
harness—not an MCP command—creates `release` in that checkout. Prefer the
pytest client above for bounded verification and automatic cleanup. Remove the
entire disposable checkout afterward. No release or GitHub push occurs here.

## Verification and publication handoff

Canonical public `markng/pytest-leela` main was verified by `git ls-remote` as
`04c3b31588cc3ce6bcdcf04151411ce19190674c`. Public tag `v0.26.0` is
`b982be61bc44e407f76c9a3d21766f301b594576`. Its JSONL writer has no difference
from main; a separately installed PyPI 0.26.0 writer was also byte-identical.
The real stdio client passed against **both main and installed PyPI 0.26.0**.

Checks performed:

- 13 new pytest-describe examples collected; all 13 pass including live SDK.
- 32 focused synthetic + existing mutant-event tests pass.
- Existing source mypy: success, 23 files.
- Clean committed-source archive: wheel and sdist build successfully; both pass
  `scripts/check_distribution.py`. An initial build in the tool-populated
  worktree included local runtime symlinks and failed; rebuilding the clean
  archive resolved it without packaging changes.
- Broad suite partition: 1745 passed / 7 skipped with
  `pytest -n 8 -q -k 'not test_timeout_events and not test_runner_deadline'`;
  the excluded files separately pass: 80 timeout-event tests and 17 runner
  deadline tests. Total: 1842 passed, 7 skipped across the partitions.
- Monolithic full-suite attempts hit the execution tool's wall-clock limit;
  the partitioned runs above completed. No CI configuration was changed.
- An early diagnostic basetemp under the repository caused pytest root discovery
  to break existing CLI fixtures. Standard external temporary directories pass;
  the new synthetic checkout has its own pytest config to avoid inheriting root.

Publication blocker: no Pith interface, GitHub CLI, or credentials are available
in this checkout. `origin` points at an unavailable input bundle, not GitHub.
A dry-run push to the canonical HTTPS repository failed with
`could not read Username for 'https://github.com'`. No credential search or
widening was attempted. Therefore ticket ownership/status updates, watcher-owner
coordination, remote checks and a normal ready PR **could not be verified or
published**. The local branch is `worker/1b071f43-synthetic-mcp`; publish it through
the normal authorized workflow when available. Do not mark the ticket complete
or merge an architecture decision on the strength of the local probe alone.
