# Multiline keyword conditional: confirmed selector defect

Ticket: `df43e8da-04c5-4b0d-a458-a1b606315b4f`; follow-up to #119.
Canonical base: `9ae6734e2b3d18f9b58ff46e55b52fe3833b0158`.
Entirely synthetic public input; no Pith code, datasets or raw logs.

## Finding

`fixture/calc.py` passes a multiline conditional expression as a keyword value.
Its `IfExp` starts on line 4 (`"yes"`), but evaluates its guard on line 5.
The false-path example covers lines 5 and 6, **not line 4**. The true-path
example does cover line 4. Both examples collect and pass unmutated.

The original selector looks up only `point.lineno`. Its nonempty true-path
selection suppresses the all-session fallback and excludes the killing
false-path example. Actual line tracing and independent cold selected/full
runs isolate **selection attribution**, without needing another source branch.
This is not missing collection, collapsed describe examples or stale imports.

This is a **new known shape**, not a reproduction or explanation of the
historical private missing-test incident. #119's negative result stands;
its full characterization was not repeated.

## Results

Matched CPython 3.13.18, pytest 9.0.3, pytest-describe 3.1.0. All-mode enabled
through `[tool.pytest-leela] operators = ["all"]`; four runnable mutants,
none pruned. Observer wraps the real selector/runner without changing returns;
separate uninstrumented native CLI verdicts agree.

`T` = `test_calc.py::describe_choose::describe_keyword::it_accepts_true`;
`F` = `test_calc.py::describe_choose::describe_keyword::it_accepts_false`.
Full selected/executed IDs and line maps are in `summary-*.json`.

| Implementation | always_true selected | Verdict | Cold selected | Cold full |
|---|---|---|---|---|
| PyPI 0.26.2 | T | survived | pass | assertion failure |
| canonical base installed from archive | T | survived | pass | assertion failure |
| fixed, normal order | F, T | killed | assertion failure | assertion failure |
| fixed, optimized order | F, T | killed | assertion failure | assertion failure |

A second native optimized run in the same directory (warm hints) retains all
four killed verdicts. The false-only control kills `always_true` on all three
implementations: no start-line coverage uses the safe fallback before the fix.
A missing start-line event **alone** does not explain the false survivor.

### Exact mutation bytes

Identical UTF-8 bytes in all four summaries (LF, final newline):

```python
def choose(flag):
    return dict(value='yes')['value']
```

SHA-256: `7892e81d4176800a7e4b1b0655f359ccd956b6826754be683f64ab8c5b08e764`.
The installed applier's `ast.unparse(tree) + "\n"` equals this independent
literal byte-for-byte. Cold replay writes the literal in a fresh directory
and runs ordinary pytest in a new interpreter with Leela disabled: no runner,
finder, eviction or applier. Failures are call-phase assertions, not errors.
This is independent application for this mutation, not a general mutation oracle.

## Localized fix

Record existing optional end coordinates for `IfExp`; union covered tests over
its inclusive line span. Selection and opt-in ordering eligibility use the same
helper. Sorted selection, fallback and old/manual points without end coordinates
are preserved. Other node kinds keep their attribution. Conservative spans can
overselect when expressions share lines, as existing line coverage already
can; this is not statement/function/global selection policy.

No mutation bytes/operators, defaults, cache format/fingerprint algorithm, timing
ordering, runner, timeouts, collector or release metadata change. Existing
cached preferred IDs retain membership checks. Newly span-aware IfExp points
use the existing span-aware fingerprint path: old no-span IfExp hints safely
miss once rather than being reused. Warm new hints were exercised. No merge, release or external
benchmark submission is part of this work.

## Reproduction

Use standalone environments with matched dependencies:

```sh
uv venv /tmp/leela-release
uv pip install --python /tmp/leela-release/bin/python \
  pytest-leela==0.26.2 pytest==9.0.3 pytest-describe==3.1.0
python docs/evidence/df43e8da-multiline/reproduce.py \
  /tmp/leela-release/bin/python /tmp/release-evidence
uv sync --extra dev
python docs/evidence/df43e8da-multiline/reproduce.py \
  "$PWD/.venv/bin/python" /tmp/fixed-evidence
python docs/evidence/df43e8da-multiline/reproduce.py \
  "$PWD/.venv/bin/python" /tmp/fixed-optimized --optimize
```

For exact canonical comparison, install a `git archive` of the base into a
separate venv, not this editable checkout. Outputs must not already exist.
Generated logs are local troubleshooting artifacts; publish only summaries.

## Verification and investigation errors

* New pytest-describe regressions: **12 passed in 0.04s**. Covers actual line
  tracing, all ternary operators, sorting/deduplication, file/span boundaries,
  fallback, legacy points and unchanged other-node attribution.
* AST analysis, engine, coverage-switch, collector, import hook and initial
  regression set: **308 passed** (before adding tracer example).
* Order optimization/hints, cached conformance, selection trace, source
  coordinates, runner deadlines, timeout events, config: **210 passed**.
* `uv run mypy src/pytest_leela`: clean, 23 source files.

Resolved investigation errors: `rg`, `which`, `gh` unavailable (use grep and
command -v). `--leela-categories=all` invalid (use pyproject). Resolving venv
python symlinks selects bare interpreter: `No module named pytest` (preserve
absolute venv path). CLI exits 1 for below-threshold mutation scores even when
clean tests pass; accept 0/1 for mutation runs and compare native verdicts,
but require clean exit 0. /tmp artifacts did not persist across tool calls;
use ignored local investigation storage. None of these errors is defect evidence.

Public push dry-run fails exactly:
`fatal: could not read Username for 'https://github.com': No such device or address`.
No public PR or remote CI can be verified here. No ticket tool or established
private operator transport is exposed; do not invent a channel or claim a ticket
update. Transfer the prepared commit through the established operator channel
when available, retain AGENTS.md's pytest-describe convention and open a normal
non-draft PR after authentication. Historical Pith behavior and the full
repository suite are not independently verified by this evidence.

Additional canonical execution/process-boundary/arithmetic-site conformance and
end-to-end tests: initial run **36 passed, 3 failed** with missing
`pytest_django`. Installing the declared extra via
`uv sync --extra dev --extra django` and rerunning the same set gives
**39 passed**. No code change was needed for these environmental failures.

Against the installed unmodified canonical base, the new fast regression file
gives **6 failed, 6 passed**; with the fix, **12 passed**. Explicit collection
confirms 12 pytest-describe items.
