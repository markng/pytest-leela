# Child mutation observation

This is the historical characterization. The [implementation follow-up](implementation.md)
changes passing attempts with observed process launches to an unscored error;
retained JSON evidence below describes the earlier runner behavior.

Ticket `3be19bda-90fa-426f-92af-f1c702d243e8`.
Public main was fetched at `bae433004e646c7b578ec414bc0f071be4ad6458`;
local imported baseline `fa35f05` has **no tree diff** against it.
This is an import/execution proof, not another cold campaign or #118 count replay.
No private source, Mac sessions, wrong-file/nested-describe work, or production
changes are involved.

## First failed proof and exact evidence

Public fixture: `prostomarkeloff/balamut`, revision
`5a123021af28b8555e0005532568eb24651bdd96`,
`bench/conformance/cf_subprocess` (MIT; see that repository's LICENSE).
Four files were downloaded unchanged from immutable raw GitHub URLs.
[public-source.sha256](public-source.sha256) identifies them.

[public-observation.json](public-observation.json) preserves target bytes (hex),
baseline/mutant child commands, return codes, stdout/stderr, paths, loader names,
bytecode/constants, Python version, coverage observation and native result.
Python **3.14.10**, pytest **9.2.0**, Leela source **0.26.4**:

- The original two assertions pass in baseline and mutant sessions. Children
  return zero and print `many\n` / `one\n`, with **identical execution evidence**.
- The parent's `Gt -> GtE` hook makes `describe(['a'])` return **`many`**;
  the original `python -m cf_subprocess.cli a` child still returns **`one`**.
  This is the first failed proof: parent mutation does not reach child execution.
- Both resolve to the **same absolute target path**, unchanged disk SHA256
  `33d1034062689e9de3ae9c740fc7c034990fa9d5c286dcb364dd45be95de161d`.
  Parent uses `MutatingLoader`; child `__main__` uses `SourceFileLoader`, no Leela
  mutation finder, and baseline comparison bytecode (`3894` vs parent `38bc`).
  Parent evidence is a separate import with the same payload, not a claim that
  child-only tests executed parent code.
- Parent per-test coverage has **no tests at mutation line 5**. Direct execution
  with explicit test selection, **no coverage filtering or measured test times**,
  still yields native `survived`, tests_run 2, no verified killing test.
  Disabling coverage cannot transport a mutant.

The executable [public probe](../../../tests/leela/fixtures/child_import_observation.py)
leaves original tests/target untouched. Inherited `sitecustomize` adds atexit
stderr observations of the actual `-m` child's `__main__`; it does not import the
target early or install a child hook. This is instrumented evidence, not an
uninstrumented performance measurement.

## Executable negative and positive controls

The new [pytest-describe characterization](../../../tests/leela/describe_child_mutation_observation.py)
has four examples, including generated describe-style tests. Isolated workers
use explicit selection and **no coverage collection**, with a passing baseline.
Parent really executes `1 - 2 == -1`. Default exec child executes `1 + 2 == 3`,
passes, and produces a native survivor. A cooperating isolated child explicitly
installs the existing hook with the same payload, executes `-1`, fails the same
assertion, and produces a verified assertion kill. This is existing hook support,
**not** an automatic child campaign mode.

Both cases run with test_times absent and with the existing deadline enabled.
No timeout expires. Child 5s and worker 20s guards are test-only failures, never
Leela timeout verdicts. [synthetic-observation.json](synthetic-observation.json)
retains exact execution pairs/results in collection order: untimed disk,
untimed cooperating, timed disk, timed cooperating.

A probe-development failure: `co_code` initially could not distinguish the
synthetic functions because CPython constant-folds both expressions. Evidence
now includes **bytecode plus constants** and separately asserts return values
and disk bytes. Neither source hashes, paths, parent coverage, nor a passing
child alone proves mutated child execution.

## Outcome evaluated; product architecture held

For the proven baseline child, an honest evidence-level outcome is
**`unsupported/unobserved` mutated child execution**, not a demonstrated genuine
survivor. Probes evaluate this label **outside** `MutantResult`; native status
remains `survived`. The cooperating child is `observed` and correctly killed.
Blanket classification of subprocesses as unsupported would discard that working
opt-in case (and processes that merely consume mutated values).

Mark's concrete remaining choice:

1. Retain the parent-only hook boundary and design execution observation plus
   accounting/reporting for unobserved child mutants; or
2. Support child transport/isolation (e.g. opt-in cooperating bootstrap or isolated
   materialized source), deciding covered exec/import paths, launcher participation,
   cleanup and preservation of original test environments.

Option 1 still needs an observation contract: missing parent coverage is not
proof of child execution, and parent execution does not imply child execution.
Option 2 needs a transport/isolation contract: exec cannot inherit `sys.meta_path`,
and `-m` executes through `__main__`. A successful cooperating `import` control
does **not** establish automatic `-m`, spawn/fork, installed-package, arbitrary
launcher or detached-child support. Neither architecture, nor any new result
schema/status/default/timeout, is committed here. Product work remains held for
that decision, rather than more counts.

## Reproduction and checks

From the Leela root (disposable paths below match retained evidence):

```sh
mkdir -p venv/public-cf
for p in pyproject.toml src/cf_subprocess/__init__.py src/cf_subprocess/cli.py tests/test_cli.py; do
  mkdir -p "venv/public-cf/$(dirname "$p")"
  curl -fsSL "https://raw.githubusercontent.com/prostomarkeloff/balamut/5a123021af28b8555e0005532568eb24651bdd96/bench/conformance/cf_subprocess/$p" -o "venv/public-cf/$p"
done
export UV_PYTHON_INSTALL_DIR="$PWD/venv/python"
uv python install 3.14
uv venv --python 3.14 venv/py314
uv pip install --python venv/py314/bin/python -e '.[dev]'
ROOT="$PWD"
(cd venv/public-cf && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH="$ROOT/venv/public-cf/src:$ROOT/src" \
  "$ROOT/venv/py314/bin/python" "$ROOT/tests/leela/fixtures/child_import_observation.py")
uv run --extra dev pytest --collect-only -q tests/leela/describe_child_mutation_observation.py
uv run --extra dev pytest -q tests/leela/describe_child_mutation_observation.py \
  tests/leela/test_process_boundary_conformance.py tests/leela/test_runner_deadline.py \
  tests/leela/test_timeout_events.py tests/leela/describe_engine_coverage_guard.py \
  --basetemp="$PWD/venv/child-evidence"
venv/py314/bin/python -m pytest -q tests/leela/describe_child_mutation_observation.py
```

Collected **4** new examples. Focused Python 3.13.18 checks: **110 passed in
15.82s**, including actual existing deadline/timeout controls. Python 3.14.10
new characterization: **4 passed in 1.58s**. These are local checks, not GitHub
Actions or a full suite/corpus/platform claim. Initial setup attempts using
`/tmp` failed across tool invocations because temporary interpreter installations
were discarded; final replay uses a durable ignored `venv/` installation.

## Source/check delivery status

The test-only branch `characterize-child-mutation-observation` is based on the
fetched canonical public main (not the unrelated imported checkout history).
Local mypy passes for all 23 source files; focused syntax/undefined-name flake8
reports zero errors; `git diff --check` passes.

GitHub publication was attempted with `GIT_TERMINAL_PROMPT=0 git push -u origin
characterize-child-mutation-observation`, but HTTPS credentials are unavailable
(`could not read Username ... terminal prompts disabled`). No PR, hosted check,
merge, or remote ticket ownership update is claimed. This environment has no
ticket-management tool or GitHub CLI. A credentialed maintainer must push this
branch, open the test-only PR, and inspect its normal Actions checks before
merging; keep the product ticket held for the architecture choice above.
