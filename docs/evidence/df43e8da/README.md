# Nested pytest-describe selection investigation

Task: `df43e8da-04c5-4b0d-a458-a1b606315b4f`
Base: `1626e6f20883b01bf36eeb93a5309c47a10259ee`
Branch: `work/df43e8da-describe-selection`

## Finding: disagreement not reproduced

This is bounded **negative evidence**, not a reproduction or a fix of the
previously reported false survivors. No production implementation changed.
Three nested leaf **function definitions** are not three pytest **items**:
this fixture collects 17 parameterized `it_*` node IDs. The actual Leela
selector retains their full parameter suffixes. No observed mutant survives.

| Code under test | pytest / pytest-describe | Layouts | Serial verdicts per layout | Cold selected / full |
|---|---|---|---|---|
| PyPI 0.26.1 | 9.2.0 / 3.2.0 | global import; nested local captures | 10 killed | 10 / 10 killed |
| PyPI 0.26.2 | 9.2.0 / 3.2.0 | both | 10 killed | 10 / 10 killed |
| Exact base checkout (locked dev environment) | 9.0.3 / 3.1.0 | both | 10 killed | 10 / 10 killed |
| Exact base checkout (matched dependencies) | 9.2.0 / 3.2.0 | both | 10 killed | 10 / 10 killed |

All used CPython 3.13.18. Each layout collects and passes 17 examples before
mutation. Type analysis reports 13 candidates, 3 pruned, 10 runnable; this is
not an attempt to manufacture the earlier count of 17 survivors. All ten
materialized source SHA-256 values match across all eight runs, including the
two layouts (only test imports differ). No ordering optimization is enabled.
Uninstrumented native CLI events agree with the observation harness in each run.

## What the experiments distinguish

* **Collection:** clean `pytest --collect-only -q` logs list all 17 node IDs.
  The actual outer session independently records exactly the same 17 items.
* **Selection:** the harness wraps `Engine._tests_for` without changing its
  return value. Per-mutant `selected` equals `covering`, with six
  `it_increases[...]`, six `it_doubles[...]`, or five `it_checks_sign[...]`
  IDs, depending on the mutated source line. These are native engine selections,
  not AST-derived test guesses or counts of leaf calls.
* **Coverage:** each mutated line has precisely its corresponding parameterized
  leaf's coverage. None of these mutants uses the no-coverage fallback.
* **Execution / result lifecycle:** recorded runner results contain positive
  call counts, executed IDs within selection, and a killing ID in selection.
  The runner can stop on the first failure, so executed IDs need not equal all
  selected IDs. Uninstrumented serial JSONL verdicts match those results.
* **Cold verdict:** for every mutant, a separate materializer process writes
  an AST-applied mutant to disk. A new ordinary pytest process runs the exact
  selected IDs; another new process runs all 17 tests after removing bytecode
  and cache. Both fail with assertion diagnostics, never collection/setup
  errors. The materializer uses the installed package's AST applier, but **not**
  its mutation runner, finder, module eviction, or result collector. This is
  runner-independent replay, not an independently implemented mutation oracle.
* **Nested state:** both module-level imports and imports captured inside the
  nested describe scope work here. This does not exhaust possible closures,
  shared behaviors, plugin registries, fixtures, or application state.

Consequently **none of collection, selection, coverage, or result lifecycle is
shown to cause the reported disagreement**. Unobserved nested/application state
remains a hypothesis, not a finding. The sanitized historical 0.26.1 report
(17 survivors, three leaf-call diagnostics, 17 collected examples, cold assertion
failures) and the separate Bike false survivor are context supplied with the
task, not independently verified evidence in this directory. Neither's source
or datasets was used. No common cause can be inferred from these experiments.

## Reproduce and inspect

Use standalone environments (do not replace the repository's current package):

```sh
uv venv --python 3.13 .venv/released
uv pip install --python .venv/released/bin/python \
  pytest-leela==0.26.2 pytest==9.2.0 pytest-describe==3.2.0
python docs/evidence/df43e8da/reproduce.py \
  .venv/released/bin/python .venv/replay-global
python docs/evidence/df43e8da/reproduce.py \
  .venv/released/bin/python .venv/replay-local --local-import
```

Output directories must not exist. Repeat in separate environments for 0.26.1
and `pip install -e .` with the matched pytest/plugin versions. The driver
asserts clean collection/test exits, native/instrumented serial agreement,
17 collected examples, and cold assertion failures. It does not interpret an
arbitrary exit 1 as an assertion kill.

`summary-*.json` provides readable per-mutant selections, covering IDs,
executed IDs, verdicts, cold exit codes, and source hashes. `raw.tar.gz` contains
unaltered logs, outer collection/selection/runner observations, native JSONL,
cold mutant specifications and materialized source, plus gate logs. Paths in
these observations are disposable public `/work` paths; nothing was redacted
from the completed-run records. The archive excludes bytecode and pytest caches.

An invalid local-import pilot is retained separately inside the archive:
pytest-describe treated public imported function names as extra examples,
producing 17 passes and three missing-fixture setup errors. The final variant
uses underscore-prefixed local aliases so only `it_*` examples collect. This
was an invalid clean baseline, **not** the reported selection/false-survivor
problem, and is excluded from the comparison matrix.

## Characterization, gates, and review choice

`tests/leela/describe_nested_selection.py` guards against collapsing 17 examples
to three leaf functions. It verifies exact per-line selected/covering node IDs
and actual kills using the real serial runner. It passes on the unchanged base;
it is not presented as a failing-before/fixed-after defect regression.
All new tests, including synthetic tests, follow `describe_*` / `it_*`.

Local validation:

* Complete default collection: 1,875 tests. Executed in four disjoint file
  batches to fit runner deadlines: **1,850 passed, 25 skipped**, no failures.
* Focused coverage/engine/runner/end-to-end suite: 338 passed.
* Final new characterization: 1 passed.
* mypy: no issues in 23 source files; `uv lock --check`: passed.
* CI's fatal flake8 rules on the project: 0 findings (exclude local `.venv`).
  An initial literal `flake8 .` also walked locally installed dependencies and
  reported 34 F822 findings in third-party `typing_extensions.py`; no source
  changes were made to hide or repair that environment artifact.
* Wheel/sdist build and existing distribution metadata checker: passed.
* Full self-mutation gate and other Python-version/floor jobs were **not** run
  locally; unchanged required CI gates remain authoritative.

No localized behavior defect or architectural requirement has been established.
The explicit choice is **no speculative selector/runner change**. If a public
fixture later demonstrates retained state, decide separately between a narrowly
proved lifecycle repair and process isolation; neither is selected here. This
work is for ordinary ready review, **not automerge**. Router/worker production,
credentials, pyproject/CI, and long warm-cache PR #110 are outside this change.

The original three-leaf selector diagnostic implementation/output is not present
here. Counting three definitions in this new fixture is **not** a reproduction
of that diagnostic and does not explain the historical survivors. A matching
public failing fixture (including any state that survives inner sessions) is
still needed before assigning a cause or calling that incident resolved.
