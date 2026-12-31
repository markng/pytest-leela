# Experimental local watch

From a trusted Git checkout with Leela and project test dependencies installed,
explicitly run `pytest --leela-watch --target src` on Linux/macOS.
The existing `python -m pytest_leela.watch --source src` entry remains available
(with `--base`, `--interval` and `--debounce` polling controls).
`src` must resolve to a source subdirectory within that checkout. Pytest executes
project code with your ordinary permissions: this is not a sandbox or authority
to run against other checkouts. No enrollment, event push, MCP integration,
network listener or background service is installed.

Watch is never enabled by default. The pytest entry requires exactly one target
source directory and rejects diff, reporting, sharding, collection-only and
parallel-run options that would conflict with its per-run scope and events.
Normal pytest test paths, selection flags and configuration are forwarded to
each child. Watch activation is removed from argv, config addopts and
`PYTEST_ADDOPTS`; children cannot recursively start a watcher. Prefer explicit
CLI activation rather than persisting the flag in project configuration.

Add `--leela-optimize-order` explicitly to either entry to use the **same normal
pytest cache** at `.pytest_cache/d/leela/order-v2.json` (or your configured
`cache_dir`). No watcher-specific ordering cache or verdict cache exists. These
are bounded advisory hints for the last verified assertion-killing test; a hint
can only reorder currently selected tests. Every mutation still runs afresh;
stale/missing hints, timeouts and infrastructure errors are not assertion kills.
Without that option, ordering optimization stays off.

Startup runs the full target. After a quiet period, tracked source-only edits
with a known Git diff use existing Leela diff selection (`--base HEAD` by
default). Test/config changes, new files, deletion, revert, ref changes and
uncertain mappings use an explicitly labeled full-target fallback. Diff mode
still collects tests; the existing coverage map selects tests for each mutant.
It is not an incremental persistent dependency index.

Watch status is JSON on stdout (not mutant JSONL); pytest output goes to stderr.
Each run reports ID, revision, scope and selection reason. `process-exited`
reports the actual exit code and local events path, not certified completion.
The plugin writes mandatory **schema-v2 JSONL** unchanged; there is no version
switch or v1 fallback. See [reports](reports.md), including separate timeout
verdicts. Empty/partial files and nonzero exits must not be interpreted as kills.
An edit detected during a run cancels its process group, removes that run's
events and emits `superseded`; stale results are not published as current.
Ctrl-C stops the watcher and its current run.

Artifacts and a single-watcher lock live in the checkout's Git metadata under
`leela-watch/`. The directory must be private, owned by the current user, and
not a symlink; the lock must be a regular, privately owned file. No user source
is rewritten. Successful results accumulate until manually removed. Use only a
trusted checkout and trusted Git metadata; concurrent malicious same-user
changes and descendants detaching from the process group are not contained.

Polling covers non-ignored Python/config files (`.py`, `.toml`, `.ini`, `.cfg`)
and tracked files with those suffixes. Other inputs and changes made and undone
between polls are not detected. No automatic pruning or correctness/performance
claim beyond this scope. This review-only feature is **excluded from 0.26.1**:
no version, release workflow, default activation or architectural PR #57 merge.
