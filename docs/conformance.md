# Conformance checks

Bounded offline baseline for **v0.25.3**, commit
`893483d055ae2f85ff2d72be54232f1accebff30` (ticket
`fb81186b-c7f5-4295-9ab0-bcf0750a3df7`). This maps repository tests, not an
external benchmark score or a claim that every Python context works.
The arithmetic correctness change already shipped in
[#104](https://github.com/markng/pytest-leela/pull/104).

## Run the offline fixtures

From the repository root, use Python 3.12+ with this checkout and development
dependencies installed, e.g. `python -m pip install -e '.[dev]'`.
Installation may need a package index; the test command needs no network or
external corpus:

```bash
python -m pytest -q \
  tests/leela/test_arithmetic_site_conformance.py \
  tests/leela/test_cached_conformance.py \
  tests/leela/test_execution_conformance.py \
  tests/leela/test_process_boundary_conformance.py \
  tests/leela/test_source_coordinates.py \
  tests/leela/test_package_initializers.py \
  tests/leela/test_import_hook_packages.py
```

Keep normal pytest plugin loading enabled for describe-style examples and
nested CLI runs. Do **not** add `--leela` to this outer command: these tests
already arrange real mutations in temporary synthetic projects. Some probes
use subprocesses to contain hard exits; production sources are not modified.

Verified on the release checkout with CPython 3.13.11, pytest 9.2.0 and
pytest-describe 3.2.0: **35 passed**. No full-suite or full-corpus rerun.
Check documentation links separately:

```bash
python -m pytest -q tests/test_documentation.py
```

## Verified coverage

Paths are relative to `tests/leela/`; counts include parametrization. These
are independently authored reductions, not copied corpus fixtures.

| Scenario | Existing proof | Observed behavior |
|---|---|---|
| Nested arithmetic sites sharing a start coordinate | [test_arithmetic_site_conformance.py](../tests/leela/test_arithmetic_site_conformance.py), 6 examples; [#104](https://github.com/markng/pytest-leela/pull/104) | Exact single-node changes for chained/mixed/multiline expressions, end-span type enrichment, distinct stable ordering fingerprints. CLI observes clean `15` and all six expected mutant values, 6/6 kills, unchanged source. |
| Warm cached target, caller, or both | [test_cached_conformance.py](../tests/leela/test_cached_conformance.py), 6; [#97](https://github.com/markng/pytest-leela/pull/97) | Scan and snapshot modes: warmed references in one interpreter yield clean/mutant/control `3/-1/3`, reset cache counters, verified kill, unchanged source. |
| Session-fixture result, nested-class method, decorated property setter | [test_execution_conformance.py](../tests/leela/test_execution_conformance.py), 3; [#101](https://github.com/markng/pytest-leela/pull/101) | Public CLI recomputes clean `7` and mutants `3/10/2`, 3/3 kills per context, unchanged source. |
| Child imports from disk | [test_process_boundary_conformance.py](../tests/leela/test_process_boundary_conformance.py), `disk_import`; [#95](https://github.com/markng/pytest-leela/pull/95) | Parent observes `3 -> -1`, fresh child reads original disk code and returns `3`: survivor. |
| Checked/ignored child failure | Same file, `checked_child` / `ignored_child` | Child returns 1 for mutated argument. Asserting the result yields a verified kill; ignoring it survives. |
| Hard exits | Same file, `exit_zero` / `exit_nonzero` (5 process cases total) | Logs prove `3 -> -1`, but exit 0 or 23 prevents a completed result. Neither is a measured survivor/kill/timeout. Watchdog expiry fails the test, not a Leela timeout verdict. |
| UTF-8 byte columns and literal tabs | [test_source_coordinates.py](../tests/leela/test_source_coordinates.py), 2; [#96](https://github.com/markng/pytest-leela/pull/96) | Actual runner observes `13 -> 3`, verified kill, exact byte-column selection, unchanged source. |
| Package initializer identity/body | [test_package_initializers.py](../tests/leela/test_package_initializers.py), 9 | Six identity checks; three CLI probes for flat/nested packages and standalone initializer observe mutated `None`, a kill and no error. |
| Mutating-loader metadata | [test_import_hook_packages.py](../tests/leela/test_import_hook_packages.py), 4 | Exact metadata for nested/top-level packages, ordinary module and initializer alias; distinct from body-execution proof. |

Initializer provenance:
[#79](https://github.com/markng/pytest-leela/pull/79),
[#82](https://github.com/markng/pytest-leela/pull/82),
[#83](https://github.com/markng/pytest-leela/pull/83),
[#84](https://github.com/markng/pytest-leela/pull/84).
The earlier #83 proof alone did not resolve standalone initializer aliases;
the current tests include the later standalone identity behavior. Public PR
descriptions establish scenario provenance, not substitute proof for this
checkout. No new tests are needed to duplicate the cases above.

## Unmeasured scope and external adapter gate

**Later focused public evidence:** the recognized reference was subsequently supplied
and verified for released 0.26.2. See the [public PyMutBench investigation](investigations/57adb139-public-pymutbench-0262.md).
The historical source blocker below applies to this v0.25.3 guide, not that later run.
The later run is not a full-corpus score.

No external PyMutBench corpus was run for this guide. Public
[#79](https://github.com/markng/pytest-leela/pull/79) names a pinned PyMutBench
`cf_init_target` fixture, but the available public issue/PR evidence does not
identify an exact external repository URL, immutable revision and documented
license. A fixture name or the word “pinned” is not a reproducible source
reference. Thus there is **no external adapter/download command here**, and no
external fixtures are vendored. Do not guess a similarly named repository or
infer its license from Leela's MIT license.

An optional adapter is deferred until authorized public evidence supplies that
exact recognized source and license. Then, separately from routine tests:

1. Record the canonical public URL, full commit and license path/text; check
   use/redistribution terms before copying anything.
2. Pin adapter code, corpus revision and dependencies; record checksums,
   interpreter/platform, commands and case selection.
3. Run clean controls and prove comparable mutants exist and actually execute.
   Keep observed values, completed verdicts, skips, errors and hard exits
   separate. Missing/unsupported mutants are not passes.
4. Keep downloads and corpus execution opt-in, outside default pytest/CI.
   A focused local pass must not be relabeled as external conformance.

Unmeasured by the command above: corpus-wide operator parity, performance,
platform/Python-version matrices, arbitrary third-party caches, all fixture
scopes or descriptor/decorator combinations, exhaustive source layouts, and
other process-start/import modes beyond the disk-import probe. These are limits of this focused
proof, not claims that the rest of the repository lacks tests. The private
ticket text is not in this public checkout: this maps publicly evidenced
scenarios, not an independently verified exhaustive private acceptance checklist.
No production settings, CI/defaults, held
[#94](https://github.com/markng/pytest-leela/pull/94) or
[#98](https://github.com/markng/pytest-leela/pull/98) behavior is changed.
