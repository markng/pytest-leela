# P8: released execution boundaries

Ticket: `57adb139-ef1d-44ce-ac87-257dfe2d388f`, public `markng/pytest-leela`.
Canonical base: `b982be61bc44e407f76c9a3d21766f301b594576` (0.26.0).

For the subsequent recognized public reference and actual 0.26.2 measurements,
see [P8 public PyMutBench probes](57adb139-public-pymutbench-0262.md). The source
blocker and delivery environment described below are historical.

## Release and provenance

Both the public GitHub latest-release API and PyPI identify **0.26.0**.
GitHub's release targets the canonical base above. The downloaded PyPI wheel
`pytest_leela-0.26.0-py3-none-any.whl` has verified SHA256
`dc57afc53b7b2f3fa42f29095ebf317b66c96eb0632f98feb51a75fa2c15e21b`.
All 22 Python modules are byte-identical to canonical `src/pytest_leela/`.
Actual wheel execution was additionally measured in a separate virtualenv.

Environment: CPython 3.13.18, Linux x86_64/glibc 2.36, pytest 9.2.0,
pytest-describe 3.2.0. Full-checkout validation also used Django 5.2.20 and
pytest-django 4.14.0. Installed-package probes use toolz 1.2.0 and sqlparse
0.6.1. Toolz declares BSD-3-Clause; sqlparse's installed license is BSD-style.
No external implementation or corpus fixtures are vendored. License texts,
source hashes and environment metadata are in the separate evidence archive.

## Existing coverage before new work

Existing deadline/event, process-boundary, warmed-cache, arithmetic-site,
execution-context and benchmark suites: **136 passed** before additions.
Runner/engine/reporting suites: **292 passed**, including causal controls and
flaky-failure confirmation. These suites were not rewritten or duplicated.

The same 136 checks replayed against the installed release wheel: **136 passed**.
Existing causal-proof examples against the wheel: **5 passed, 216 deselected**.
A copied harness points `src` at wheel site-packages so existing child probes'
explicit source path resolves to the release. Test bodies are unchanged.
Keep pytester basetemp outside the checkout (e.g. `/tmp/p8-release-probes`), so
nested projects do not inherit repository root/configuration.

## Focused installed-package measurements

New tests: [describe_p8_release.py](../../tests/leela/describe_p8_release.py).
Worker: [p8_worker.py](../../scripts/p8_worker.py).
All generated tests follow pytest-describe (`describe_*` / `it_*`).

| Target | Native mutant | Evidence | Classification |
|---|---|---|---|
| `toolz.itertoolz.partition_all` | **194**, line 751, Add → Sub in `lo = mid + 1` | Clean tail completes; mutant yields first partition then stalls; returns in ~6.01s; passing post-control; unchanged source | **timeout**, not assertion kill; no verified killing test |
| `sqlparse.sql.TokenList.token_index` | **176**, line 313, Add → Sub | Integer/token starts: `[2,2] → [0,-1] → [2,2]`; fresh call assertion fails; unchanged source | **verified assertion kill** |

IDs cover the **entire single target module**, using Engine's default typed
point enrichment/operator ordering before selection. They are not renumbered
to the selected cases or mapped to foreign IDs. They depend on pinned versions
and source hashes. Missing/ambiguous comparable mutants fail, never silently
pass. Both cases have passing baseline and post-mutant controls in one worker.

The outer POSIX watchdog uses an isolated process group, file-backed output,
and bounded waits. Three describe examples exercise exit 0, exit 23 and
watchdog expiry with inherited child processes; each confirms the child stops.
Watchdog expiry raises a test failure, never a Leela verdict. All five new
examples pass against canonical source and the actual wheel.

## Unsupported and unmeasured scope

* Existing process probes on the wheel observe parent `3 → -1`. A new child
  importing the on-disk target sees original `3`: **survivor**, an in-memory
  mutation propagation limitation, not an assertion kill.
* Checking a child's nonzero return code gives a verified kill; ignoring it
  survives. These are distinct oracle controls.
* `os._exit(0)` and `os._exit(23)` terminate the worker without a completed
  result: **unsupported hard exits**, not kills, survivors or timeouts.
* Existing cache probes (target, caller, both; scan/snapshot) show
  clean/mutant/control `3/-1/3` and reset counters. Flaky setup/import failures
  remain errors unless a clean control passes and the same failure recurs.
  Call-phase assertion flakiness is not universally detected.
* Existing deadline checks verify blocked `Condition.wait`, continuation to
  mutant 65 after timeout mutant 64, caller-alarm preservation and cooperative
  fallback. Hard interruption only applies on the main POSIX thread without
  an owned alarm; other contexts have **no hard cap**. Signal-resistant/native
  code and descendants that detach their process group are not certified.
* No recognized immutable **PyMutBench corpus URL/revision/license** is present
  in the supplied request or checkout. As documented in `docs/conformance.md`,
  that corpus remains **unmeasured / adapter blocked**. Local reductions are
  not relabeled as external PyMutBench conformance or a corpus score.
* No platform matrix, corpus-wide sweep or performance claim. Existing
  benchmark checks validate reporting/plugin behavior, not throughput.

No new production regression was established for the selected installed-package
cases. Therefore **no production fix** is justified by this evidence. Production
timeouts, default architecture, CI gates and independent PR #110 are untouched.

## Reproduction

Use Python 3.12+ (measured with 3.13.18):

```sh
python -m pip install -e '.[dev,django]' 'django>=5.2,<6' \
  'toolz==1.2.0' 'sqlparse==0.6.1'
python -m pytest --collect-only -q tests/leela/describe_p8_release.py
LEELA_P8_EXTERNAL=1 python -m pytest -q tests/leela/describe_p8_release.py
python -m pytest -q tests/leela/test_runner_deadline.py \
  tests/leela/test_timeout_events.py tests/leela/test_cached_conformance.py \
  tests/leela/test_process_boundary_conformance.py \
  tests/leela/test_arithmetic_site_conformance.py \
  tests/leela/test_execution_conformance.py tests/leela/describe_benchmark.py
python -m pytest -q tests/leela/describe_runner.py tests/leela/describe_engine.py \
  tests/leela/test_reporting_outcomes.py
python -m pytest -q
```

For literal release-wheel workers, make a second virtualenv and install
`pytest-leela==0.26.0`, `pytest==9.2.0`, `pytest-describe==3.2.0`,
`toolz==1.2.0`, `sqlparse==0.6.1`. Run the new file with that interpreter and
`LEELA_P8_EXTERNAL=1 LEELA_P8_PACKAGE=/absolute/release/site-packages`.
The worker's explicit PYTHONPATH selects the wheel; results record its path.

Full suite: **1817 passed, 7 skipped** (two new external probes opt-in).
The first full run lacked pytest-django: three dependency failures resolved
by installing the documented optional dependency. Initial release-harness
attempts inherited the wrong rootdir (plus an omitted helper). Those logs
are preserved separately, not reported as Leela mutant verdicts.

## Delivery

The guest has no `gh` publisher; its sole origin is a missing host-local
bundle path, not a writable remote. No credentials were read or substituted.
Delivery is a verified incremental Git bundle, checksummed evidence archive
and ready-to-publish PR text, not a claim that a PR was opened. Apply with the
normal authorized publisher and retain these limitations.
