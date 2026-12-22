# Ticket 7d89e4d6: locally validated follow-up to PR #114

Base: `7ee4a68`. This is a local patch, not a hosted validation receipt.

## Concrete gate error

`tests/leela/describe_mcp.py` imported `pytest_leela.mcp` during collection.
The reported Eq -> NotEq module guard mutation therefore ran argparse during
collection with pytest's arguments. The patch removes this collection-time
import and adds an inert-import example inside a test body. Guard inversion
should now fail an ordinary test rather than abort collection. The exact reported Eq -> NotEq guard expression now collects successfully
and fails ordinary tests; no INTERNAL_ERROR is counted as a kill. The import
example reloads the module so prior CLI imports cannot hide guard behavior.

## Assertions and privacy

New pytest-describe examples exercise inclusive slow-kill thresholds, invalid
numeric types and paths, generation identity validation, invalidation racing
the second journal read, assertion evidence on non-kills/timeouts, and safe
resource/CLI diagnostics. Raw exception messages are no longer serialized in
status diagnostics or CLI error messages. Existing stdio survivor/slow-kill
integration and CLI fallback examples are preserved.

No mutation selection, module exclusions, deadlines, workflows or scoring
checks were changed.

## Survivor accounting still pending

The supplied hosted baseline reports 1440 killed / 1456 scored, 16 survivors,
50 additional pruned, plus mutant 473's INTERNAL_ERROR. Nine mcp_status and two
mutant_events survivors belong to this slice. Their exact expressions and
hosted artifacts are not available in this checkout, so this patch does not
claim all eleven are killed or classify any as intended equivalents. The
remaining five must be mapped to exact runner/shard expressions before being
called unrelated. Knowable boundary assertions have been added; equivalence
requires an expression-specific argument, not merely a passing ordinary test.

## Local validation after runtime repair

Runtime: Python 3.13.18, uv 0.13.13. Dependencies installed from unchanged
`uv.lock` using `uv sync --locked --extra dev --extra django`.
Environment for uv commands:

```sh
export UV_PYTHON=/work/.delivery-runtime/python/bin/python3.13
export UV_CACHE_DIR=/work/.delivery-runtime/cache
export UV_PROJECT_ENVIRONMENT=/work/.delivery-runtime/venv
```

- `uv lock --check`: pass (54 packages).
- Focused collection: 83 tests; focused execution: **83 passed**.
- Full collection: 1915 tests. All collected files executed in three disjoint
  groups: **1907 passed, 8 skipped**. Group manifests and exact per-group
  summaries are in `7d89e4d6-receipts.txt`. A prior single-process run was
  terminated by the command time limit; it is not counted as a pass.
- `uv run --locked --extra dev --extra django mypy`: success, 25 source files.
- `git diff --check` and `git diff --cached --check`: pass.

## Exact reported mutant-473 characterization

Applied only `src/pytest_leela/mcp.py:99`,
`if __name__ == "__main__":` -> `if __name__ != "__main__":` temporarily.
The original source SHA-256 is
`fe35796c979f61e677754394024ec3b83ce489449d0601afc7a314faa7a4efdf`.

- Focused collection under the mutant: **83 collected**, exit 0.
- Isolated inert-import example: **1 failed**, exit 1, `SystemExit: 2` from
  argparse in the test body, not collection.
- Both focused files under the mutant: **6 failed, 77 passed**, exit 1.
- No `INTERNALERROR` in these mutant runs. Source restored byte-for-byte in a
  `finally` block; the final focused suite passes with the original guard.

This characterizes the exact expression reported for ID 473; a numeric ID is
not independently mapped to a hosted artifact in this checkout. It is a local
ordinary-test kill, not a hosted gate/scoring receipt.

## Controller handoff

No full mutation experiment was duplicated; no hosted jobs were launched.
No mutation selection, module exclusions, deadlines, workflows, or scoring
checks changed. No force-push, merge, or default-branch changes were made.
Origin remains the input bundle. The controller must push the follow-up commit
normally to the existing PR #114 ref and run the unchanged hosted gate.
The eleven exact survivor expressions and remaining five mappings above still
require hosted artifacts before claiming resolution or equivalence.

Preserve pytest-describe (`describe_*` / `it_*`) for touched and generated tests,
including downstream contributors, replayed changes, and handoffs.
