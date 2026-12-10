"""Bundled guidance printed by ``pytest --skill``."""

SKILL_MARKDOWN = r"""---
name: pytest-leela
description: Write or improve Python tests using pytest-leela mutation results.
---

# Mutation testing with Leela

1. Run the ordinary tests first. Fix any failure before interpreting mutants.
2. Focus on the change: `pytest --leela --diff origin/main` or
   `pytest --leela --target src/example.py`. Add `--leela-jsonl events.jsonl`
   (a new file) for machine-readable completion events.
3. For a survivor, read the original code and the exact mutant. Find an input
   or state where their observable behavior differs. Add the smallest test of
   the real contract, not an assertion about implementation or the mutation.
4. Assert outputs, side effects, and error paths that matter. For a branch,
   include inputs on both sides of the decision. Make fixtures deterministic;
   replace slow external boundaries with fakes where the contract allows.
5. Re-run the focused ordinary and mutation tests. An error is not a kill:
   resolve collection, fixture, or environment problems before scoring.
   If no valid input distinguishes a mutant, explain why instead of adding
   a brittle test or weakening the gate.

## Opt-in local read-only MCP (experimental; not the 0.26.1 release)

Nothing starts by default. From the reviewed feature checkout, install into
your trusted project environment: `python -m pip install '.[mcp]'`. For a built
wheel use `python -m pip install '/absolute/path/pytest_leela-VERSION-py3-none-any.whl[mcp]'`
(substitute the actual wheel path). Public release wheels may not yet include
this experimental feature; installing a release does not opt you into it.
The watcher remains separate PR #57 (verified seam at d69f65b), not bundled or
merged here. Check `pytest --help` for `--leela-watch`; if unavailable, use the
ordinary CLI fallback below. Never install a second watcher.

With that companion available, from the trusted checkout on Linux/macOS, first
run `pytest` successfully. In terminal A, start the existing watcher explicitly:

```bash
ROOT="$(git rev-parse --show-toplevel)"
EVENTS="$(git rev-parse --absolute-git-dir)/leela-watch"
(umask 077; mkdir -p "$EVENTS")
pytest --leela-watch --target src > "$EVENTS/status.jsonl"
```

Use `>` (new/truncated status journal), not `>>`. Only one watcher may own the
checkout. Its pytest output stays on stderr; stdout is the status seam. The MCP
reader never starts tests. Do not pipe watcher stdout into MCP protocol stdin.

Configure a local stdio MCP client (replace every absolute path; use the Python
executable from the environment containing this build and its MCP extra):

```json
{
  "mcpServers": {
    "leela": {
      "command": "/absolute/project/.venv/bin/python",
      "args": ["-m", "pytest_leela.mcp",
               "--checkout", "/absolute/project",
               "--status", "/absolute/project/.git/leela-watch/status.jsonl",
               "--events-dir", "/absolute/project/.git/leela-watch",
               "--soft-time-threshold", "1.0"]
    }
  }
}
```

For Git worktrees, substitute `git rev-parse --absolute-git-dir` for `.git`.
Read `leela://mutation/status`; subscribe via `resources/subscribe` for change
notifications, then read the latest snapshot. Reconnect by reading again.
Deduplicate by `(identity.checkout, identity.revision, identity.run, mutant_id)`;
mutant integers alone are only run-local. Notifications are invalidations, not
an exactly-once event bus: reconnect does not replay notifications. Snapshots
contain the current generation only. Drop old feedback on identity change,
`superseded`, or `unknown`. A revision identifies HEAD, not uncommitted content;
the watcher's unique run identifies each dirty generation.

`survived` is separate from `slow_kill`. A slow kill requires an explicit
`assertion_backed: true` JSONL extension, `verdict: killed`, and full runner wall
time at least the configurable positive finite soft threshold (seconds). Older
v2 writers remain readable but their kills cannot be called assertion-backed or
slow kills. Errors, deadlines and elapsed time alone are never assertion kills.
The threshold is advisory, not a deadline or performance regression proof.
For survivors, inspect the source/operator and add an observable-contract test.
For slow kills, inspect test/fixture cost without weakening assertions.

Rows arrive before batch completion. `running` is watcher status, not proof the
batch passed; `process-exited` carries the actual exit code. Exit 1 may mean a
survivor or aborted/error run. Even exit 0 does not certify completeness:
`completion_verified` is always false. Empty/partial JSONL is not success.
Feedback is current only to the watcher's polling seam, not instantaneous edit
or stale-input detection. A dead/missing watcher lock yields `unknown` with no
feedback. Stop the watcher with Ctrl-C; no daemon is installed.

CLI fallback, without an MCP client (in terminal B, same ROOT/EVENTS definitions):

```bash
python -m pytest_leela.mcp --checkout "$ROOT" \
  --status "$EVENTS/status.jsonl" --events-dir "$EVENTS" \
  --soft-time-threshold 1.0 --once
```

Without the watcher companion, use ordinary finite runs on current main:

```bash
pytest
# Choose a new path; existing JSONL is never overwritten.
pytest --leela --target src --leela-jsonl /tmp/leela-events-unique.jsonl
# Check the exit code and stderr; inspect flushed rows while the run continues.
cat /tmp/leela-events-unique.jsonl
```

### Optional: missing lines and branches

When your project already runs pytest with pytest-cov, wrap that same **clean**
test command to capture an additional snapshot. This is not a mutation run;
omit mutant options. The wrapper runs pytest once, writes only its private
report and the named snapshot, and does not change your test or CI configuration.
Supply `--source` for each source file or directory in the report scope and
`--watch` for relevant test paths and configuration. Paths are relative to the
checkout. Choose a dedicated snapshot path; each capture replaces that snapshot.
Do not use the same output for concurrent captures.

```bash
python -m pytest_leela.mcp_coverage --checkout "$ROOT" --source src --watch tests \
  --output "$EVENTS/coverage-snapshot.json" -- \
  --cov=src --cov-branch '--cov-report=json:{coverage_json}'
```

Keep the literal `{coverage_json}` destination in the existing pytest-cov
arguments (replace any other JSON report destination for this run). The reader
does not install pytest-cov, rerun tests, or open a network listener. Add
`"--coverage-snapshot", "/absolute/path/to/coverage-snapshot.json"` to the MCP
client arguments. Read or subscribe to `leela://coverage/status`; it is separate
from `leela://mutation/status` and available before the mutation watcher starts.

A ready snapshot reports checkout-relative files with `missing_lines` and
`missing_branches` (source/destination line pairs as reported by coverage.py;
a negative destination identifies an exit). If branch measurement was omitted,
`branch_coverage` is false and `missing_branches` is null, not zero.
`unmeasured_files` lists source files in scope absent from the report. Missing,
invalid, or failed reports are unavailable, not full coverage. Edits to the
configured source/watch paths or a different active watcher revision invalidate
the snapshot. The resource is only as complete as the chosen test and source
scope. Missing coverage is not a mutant survivor, a timeout, or a slow kill.

The MCP surface has fixed read-only JSON resources and subscriptions only: no tools,
commands, project imports, HTTP transport, credentials, public listeners, source
writes or client-selected filesystem paths. Run only on trusted local artifacts
with ordinary user permissions. It is not a sandbox against malicious same-user
filesystem races. Do not expose it through a network bridge. All new/touched
pytest tests and generated fixtures must use pytest-describe (`describe_*` /
`it_*`), retaining assertions and verifying actual collection.
"""
