# Ticket 14d788da-d484-4dae-8313-c46869679e55: warm-cache false survivor

## Scope and finding

Reviewed input only: `prostomarkeloff/balamut`, immutable commit
`5a123021af28b8555e0005532568eb24651bdd96`,
`bench/conformance/cf_cached`. Verbatim source/config and upstream MIT notice
are committed as data under `tests/fixtures/cf_cached/`; its README records
paths and SHA-256 checksums. No other external corpus code was executed.

Confirmed using the **published pytest-leela 0.25.3 wheel**, CPython 3.14.2,
pytest 9.2.0, Linux x86_64. The exact original fixture passes its two clean
tests. Its four runnable mutations have these results:

| ID | Site / replacement | Published | Fixed checkout |
| --- | --- | --- | --- |
| 0 | rates.py:6:4, int_literal / negate | survived | killed |
| 1 | rates.py:10:4, expr / None | killed | killed |
| 2 | rates.py:10:11, Mult / Add | killed | killed |
| 3 | rates.py:10:11, Mult / FloorDiv | killed | killed |

Verified selection traces for ID 0 (trace mode executes no mutants):

- Published: `["tests/test_rates.py::test_warm_cache"]`.
- Fixed: `["tests/test_rates.py::test_price", "tests/test_rates.py::test_warm_cache"]`.

The body executes only while warming. A later cache hit has no Python body
frame, so ordinary line tracing omits the dependent assertion. This is a
**selection omission**, not stale cache restoration:

1. The published runner, explicitly given both original test IDs, reports
   `killed=True`, `tests_run=2`, `error=None`, and
   `verified_killing_test="tests/test_rates.py::test_price"`.
2. A separate fresh materialization of the exact source with only `return 10`
   changed to `return -10`, using plain pytest without Leela, yields
   `1 passed, 1 failed`: `test_price` asserts **-20 == 20**.

## Fix and independent regression

`src/pytest_leela/coverage_tracker.py` snapshots hit counts for module-global
stdlib `lru_cache` wrappers in target modules. When a hit is observed, it adds
that wrapped target function's code lines to the current test's coverage.
It does not clear caches, call user cache protocols, wrap/replace dependencies,
or mark unrelated functions in the file covered. Builtin cache-info access
bypasses instance overrides. Aliases are deduplicated.

The selector, fast-first/order-hint implementation, runner restoration,
isolation, supported floors, CLI defaults, plan/trace schemas, and CI
self-check gate are unchanged. This does not implement architectural #107–109.

`tests/leela/describe_cached_selection.py` has three collected examples:
standard and optimized CLI runs, each requiring four comparable mutants and
four completed kills, unchanged target bytes, and an independent fresh
materialized failing witness; plus a focused hit-coverage/cache-state test.
The CLI fixtures preserve original assertions/order, adapting import/layout
and names to the contributor convention. All new/touched pytest tests and
fixture-generated tests must use pytest-describe (`describe_*` / `it_*`).
Pass that convention to downstream replay/publication contributors.

This is deliberately bounded: module-global stdlib caches of target Python
functions, observable hit-count increases between setup and teardown. It is
not a general dependency graph, arbitrary decorator/cache support, coverage of
cached non-target callers, or proof about counters reset/replaced during a
test. Conservative whole-function line attribution can select extra tests
for branches not taken on the cached call. Existing independent runner cache
oracles remain intact.

## Reproduction from committed input

Use separate approved environments for published 0.25.3 and the checkout,
both on CPython 3.14.2; do not install/release anything globally.
From the repository root, materialize the original input in a scratch directory:

```sh
F="$PWD/tests/fixtures/cf_cached"
D=$(mktemp -d)
mkdir -p "$D/src/cf_cached" "$D/tests"
cp "$F/pyproject.toml.txt" "$D/pyproject.toml"
cp "$F/__init__.py.txt" "$D/src/cf_cached/__init__.py"
cp "$F/rates.py.txt" "$D/src/cf_cached/rates.py"
cp "$F/test_rates.py.txt" "$D/tests/test_rates.py"
cd "$D"
# PY is the absolute interpreter path for the environment being checked.
PYTHONPATH="$D/src" "$PY" -m pytest -q
PYTHONPATH="$D/src" "$PY" -m pytest -q --leela --target src/cf_cached/rates.py
```

Published mutation run exits 1 with 3/4 kills; fixed run exits 0 with 4/4.
For traces, use fresh output names for each environment:

```sh
PYTHONPATH="$D/src" "$PY" -m pytest -q --target src/cf_cached/rates.py \
  --leela-write-plan=plan.json --leela-shard-count=1
PYTHONPATH="$D/src" "$PY" -m pytest -q --target src/cf_cached/rates.py \
  --leela-plan=plan.json --leela-shard=0/1 \
  --leela-selection-trace=trace.json --leela-selection-mutant=0
```

For the independent witness, materialize a **new directory**, change only
`return 10` to `return -10` in rates.py, and run plain pytest. Do not reuse
same-size timestamp bytecode from a prior materialization.

## Validation and publisher handoff

- CPython 3.14.2 / pytest 9.2.0: all **1,794** tests pass in two disjoint
  batches (1,429 + 365; split the sorted top-level `tests/leela/*.py` list
  after 40 files, excluding `__init__.py` and `timeout_helpers.py`; add
  `tests/target` and `tests/test_documentation.py` to the second batch).
  Django tests used Django 5.2.20 and pytest-django 4.10.0.
- Focused cache/ordering suite: **54 passed** on 3.14.2 and on the supported
  floor combination CPython 3.12.16 / pytest 7.0.0 / pytest-describe 2.0.0.
- `python -m mypy`: success for all 21 source files.
- New test collection: three pytest-describe examples (two parametrized CLI
  cases and one unit example).
- Exact original external fixture: 2 clean passes; fixed CLI 4/4 kills.
  Independent exact materialization: expected `-20 == 20` failure.

Focused command:

```sh
python -m pytest -q tests/leela/describe_cached_selection.py \
  tests/leela/describe_coverage_tracker.py tests/leela/test_cached_conformance.py \
  tests/leela/test_optimize_order.py
```

The full repository mutation self-check has **not** been run here. Do not
waive it or treat unit-suite success as its substitute. The normal GitHub
publisher must run the existing unchanged CI gate, including:

```sh
python -c "
targets = [f for f in __import__('glob').glob('src/pytest_leela/*.py')
           if not f.endswith('__init__.py')]
print(' '.join(f'--target {t}' for t in sorted(targets)))
" | xargs pytest --leela --leela-optimize-order
```

Publish the working branch through normal GitHub review only after gates
pass. No package release, credentials, outreach, or architectural follow-up
is authorized by this handoff. No Pith status API was available in this
checkout; this committed record is the durable ticket handoff.
