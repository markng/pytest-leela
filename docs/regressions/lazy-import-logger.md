# Lazy-import logger assignment: order-sensitive false survivor

Base source: public main
6c23a26dbc5bb252e2f592148907038ca956ec6f (import commit d44bbb5).
Only synthetic source is used; no downstream application code is included.

## Replay

The fixture is `tests/leela/fixtures/lazy_import_logger/`. Copy its four
files to an isolated directory, renaming `test_toy.py.txt` to `test_toy.py`.
The `.txt` suffix prevents accidental collection in this repository's suite.
With this checkout installed, run:

```sh
python -m pytest --collect-only -q
python -m pytest --leela --target toy.py --max-cores 1 --leela-jsonl forward.jsonl
python -m pytest \
  test_toy.py::describe_emission::it_emits_an_exception_record \
  test_toy.py::describe_entry::it_delegates \
  --leela --target toy.py --max-cores 1 --leela-jsonl reversed.jsonl
python -m pytest -k emits --leela --target toy.py --max-cores 1 --leela-jsonl alone.jsonl
```

For the cold control, copy the fixture independently and replace only
`logging.getLogger(__name__)` with `None`. Ordinary pytest fails with
`AttributeError` in the emission example. Original source passes both examples
before and after mutation runs; native mutation does not edit the source.

Replayed locally on Python 3.13.18, pytest 9.0.3, pytest-describe 3.1.0,
pytest-leela 0.26.4 (editable). Also replayed the same matrix and cold controls
with the supplied witness pins (pytest 9.0.2, pytest-describe 3.1.0).
Raw native verdict rows and tested source hashes are in
`lazy-import-logger-results.json`.

| Scenario | Base | Fixed |
| --- | --- | --- |
| delegation then emission | survived | killed |
| emission then delegation | killed | killed |
| emission alone | killed | killed |
| cold logger=None, ordinary pytest | fails | fails |
| original, ordinary pytest | 2 passed | 2 passed |

## First proven divergence

The outer coverage run attributes `toy.py:3` to the delegation example, which
performs the first lazy import. The emission example executes `toy.py:9-10`,
not the module initializer. The engine selects only the delegation example
for the line-3 mutant. Thus the later consumer is absent from the mutant run.
Reversing the examples attributes the initializer to emission instead.

A diagnostic hook around call and teardown on base source established:

* At delegation call entry, `toy` is not yet in `sys.modules`.
* After delegation, the mutant module uses `MutatingLoader`, its `logger` is
  `None`, and `emit` is the test's mock.
* After monkeypatch undo, `emit.__globals__ is vars(sys.modules['toy'])` and
  `emit.__globals__['logger'] is None`.
* No emission example runs in this mutant session.

So the mutant is visible; undo restores the mutated module's original
function, not a stale function from an unmutated module. This is coverage
selection, not evidence of a pytest-describe collection bug, broken logging,
Django signals (#129), cache (#110), or a subprocess boundary problem.

## Correction and boundary

AST analysis identifies expressions evaluated in the module's eager scope:
module statements, class bodies, decorators, defaults and annotations.
Function/async-function/lambda bodies remain deferred. Import-time mutants
use the existing full selected-session fallback rather than narrowing to
who happened to import first. Function-body mutants retain line selection.
Selection is conservative (including generator expressions and annotations
that an interpreter may defer); it is not a dynamic dependency graph and
makes no new guarantee about helpers called only during initialization.

Defaults, operators, scoring, timeout calculations, and verdict schema are
unchanged. The regression uses pytest-describe, real caplog text, native CLI
runs in both orders and alone, and an independent cold materialization.

## Validation / publication status

* New examples: 10 collected and passed, about 2 seconds.
* Entire 1,934-item collection exercised in bounded file batches:
  **1,906 passed, 28 skipped** on Python 3.13.18 / pytest 9.0.3.
* `uv lock --check`, `mypy`, and the workflow's flake8 selection passed.
* Exact unpartitioned `pytest` and the workflow's all-source
  `pytest --leela --leela-optimize-order` self-check were attempted. The
  command harness terminated each before completion; neither is a pass.
* Hosted normal CI (Python 3.12 pytest floor, 3.13/3.14 matrix, full mutation
  self-check) is still required. No workflow/gate was weakened or skipped.
* This checkout has no Git remote or GitHub credentials, so no public PR
  could be opened or marked ready. Do not label this ticket ready/verified
  until a normal public PR's exact required checks pass.

The private-method signature used by existing observation scripts remains
unchanged. Import-time mutants use the existing no-coverage fallback rather
than adding a keyword to those instrumentation points.
