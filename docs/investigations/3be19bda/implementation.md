# Unverified child execution is not survival

This implementation follows the [public characterization](README.md); the
historical JSON observations remain unchanged. It does not attribute any other
nested-pytest or import incident to this process-boundary defect.

## Contract

Keep the serial, in-process import-hook backend. If the selected mutant tests
otherwise pass but a process launch was observed during that inner pytest
session, return the existing `error` status with `child mutation visibility
unverified`. Preserve test counts and IDs. Exclude the result from both survivor
lists and scoring. The existing default `fail_on_error = true` fails the CLI;
setting it to false still works. No new CLI flag, result field or JSONL schema.

This is deliberately conservative, not child execution verification: an
unrelated child or a launch that raises can also make a passing attempt unscored.
Even an explicitly cooperating child's passing assertions cannot establish
survival through this observer. Checked assertion failures still kill; ordinary
non-call failure confirmation, prior errors and deadlines keep their existing
precedence. No disk source mutation, automatic propagation or isolated backend
is introduced. See [execution limits](../../execution.md#child-process-observation).

Audit events alone were insufficient in the first implementation: Python 3.12
multiprocessing spawn/forkserver controls returned no launch observation. A
scoped, delegating `BaseProcess.start` observer fixes that gap, including repeated
launches through a warm forkserver. It restores the prior method on success or
exception. Audit observation covers Python subprocess and OS launch APIs, even
from test-created threads, retaining event names only (not child arguments).

## Public proof

The immutable `cf_subprocess` revision and SHA-256 manifest linked in the original
characterization were downloaded unchanged and verified before replay. With
Python 3.12.16 and explicit original test selection, both original assertions
still pass; the parent hook executes `Gt -> GtE`, while the child executes the
original bytes via `SourceFileLoader` at the same path. The result is now
`error`, `tests_run = 2`, no verified killing test, and no parent coverage at the
mutation line. This distinguishes an observed boundary from zero tests or a
timeout. The existing public probe now asserts that result.

An independent scratch copy, with no Leela hook, was run twice through:

| Source state | Original test results |
|---|---|
| Baseline | 2 passed |
| Only `len(args) > 1` replaced with `len(args) >= 1` | 1 failed by assertion, 1 passed |
| Byte-for-byte restoration | 2 passed |

Baseline/restored source SHA-256:
`33d1034062689e9de3ae9c740fc7c034990fa9d5c286dcb364dd45be95de161d`.
Materialized mutant SHA-256:
`fa5e1347928f028cfcf5f663b79d2468ca4d1207c21316ae2bdb8e0feb18058b`.
No claim is made that an unscored result now kills this mutant: that would require
a separate child execution/transport contract.

Offline synthetic tests preserve the original parent/child path, bytecode plus
constants, disk hash, return value and assertion checks. Their independent cold
oracle repeats baseline/mutation/restoration twice without changing the assertion.
They exercise timed and untimed runs, ordinary child failures and ignored child
failures, and hard exits without a result. New tests also cover observer scope,
threads, nesting, fork inheritance, exception restoration, scoring and CLI/JSONL/
HTML behavior with both error policies. New and touched pytest examples, including
generated tests, use `describe_*` / `it_*` without changing global discovery.

Multiprocessing controls exercise the actual default plus explicit fork, spawn
and forkserver where available, including two launches per observation and an
independent scratch-source oracle. They do not force a global start method.
Python 3.14.11 on Linux passed with its actual non-fork default; the test asserts
that default is forkserver or spawn. Explicit fork inherits the parent binding;
spawn/forkserver load baseline source; all load the materialized cold mutant.

## Validation

Use disposable tooling outside the checkout, with a clean environment and HOME,
and the verified uv 0.14.0 bootstrap. In separate source copies:

```sh
uv sync --locked --extra dev --extra django --python 3.12
.venv/bin/python -m pytest --collect-only -q \
  tests/leela/describe_process_observation.py \
  tests/leela/describe_child_mutation_observation.py \
  tests/leela/test_process_boundary_conformance.py
.venv/bin/python -m pytest -q \
  tests/leela/describe_process_observation.py \
  tests/leela/describe_child_mutation_observation.py \
  tests/leela/test_process_boundary_conformance.py \
  tests/leela/describe_runner.py tests/leela/test_runner_deadline.py \
  tests/leela/test_timeout_events.py tests/leela/describe_engine_coverage_guard.py \
  tests/leela/test_reporting_outcomes.py tests/test_documentation.py
.venv/bin/mypy
```

Collected **30** process-focused examples. Python 3.12.16 focused validation:
**359 passed** (including documentation, runner, deadline and reporting tests).
A separate process-focused repetition passed **30/30**. Python 3.14.11 passed
**30/30** in its own locked source copy; its observed default was **forkserver**.
Both versions passed the project's strict mypy configuration (**24 source
files**). The Python 3.12 full suite (`.venv/bin/python -m pytest -q`) completed:
**1,917 passed, 28 skipped** in 860.88 seconds. The strengthened HTML payload
assertions also passed separately on both versions. A wheel built from the source distribution passed isolated
plugin import and real subprocess-observation smoke checks outside the source
copy. `git diff --check` passed.

Python 3.14 uses its own locked source copy and runs the three process-focused
files above. No private source, logs, commands or customer data were used in
these reproductions or added to the patch. This is local CPython/Linux validation,
not a claim about remote workers, native launch bypasses or every platform.
