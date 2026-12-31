# Execution model and Python API compatibility

[Documentation index](README.md) · [Project overview](../README.md)

### Clean baseline before any mutant

Before the first mutant, Leela runs an unmutated baseline for each execution mode
using the union of the tests selected for that mode. If anything fails or errors there, the run aborts
with `leela: aborted: tests do not pass with no mutation applied (...)` and a non-zero exit,
and no mutants are scored. Without this check, a test that fails for an unrelated reason (a
fixture that cannot run in-process, a missing service) would score every mutant as killed.

### pytest-django

pytest-django blocks database access for the whole session and only restores it at
unconfigure, after leela has run. Leela lifts that outer block for the duration of its run
(through pytest-django's own `django_db_blocker.unblock()`), so database tests in the inner
sessions can open connections as they do in a normal run.

When a target belongs to Django’s loaded model or admin registry, Leela
starts a fresh Python interpreter for its baseline and each trial, including
clean controls and confirmations. The import hook runs before Django loads the
app. Re-importing a model in a live registry can otherwise create two classes
with the same name, and a failed import can leave the next test’s database
access blocked. A repeatable target import failure counts as a kill only when
the unmutated control passes.

Trials are still serial. Expect startup cost per attempt. Use settings that
pytest can load in a new process and guard scripted entry points with
`if __name__ == "__main__":` as required by Python’s spawn method. A fresh
interpreter does not reset external services or a reused database.

Other targets still run in-process. In a mixed batch, listing a model as
another target does not evict its registered class. As before, a function
imported at module scope by a retained model or admin may keep its original
binding when that function’s own module is the target.

### Repeated Django sessions with `--reuse-db`

pytest-django 4.14.0 skips database teardown with `--reuse-db`, leaving Django's
live database NAME set to the last test name. In repeated in-process pytest
sessions, a derived name can therefore grow (`test_`, `test_test_`, ...),
eventually exceeding PostgreSQL's 63-byte identifier limit. This also happens
with direct repeated `pytest.main()` calls without Leela loaded.

The smallest effective workaround is a short, dedicated explicit
`DATABASES[alias]["TEST"]["NAME"]` in test settings, leaving room for parallel
worker suffixes. Never use a production database name. Fresh database runs
also restore NAME but lose reuse. An embedding caller can instead close the
test connection and restore both settings and connection NAME in `finally`.
See the [synthetic comparison and exact lifecycle owner](
investigations/a9b31d3e-django-test-database.md) for reproduction and limitations.
This is separate from retained Django registry identity handling above.

### Installed packages are never reloaded

Between mutants leela evicts the project's own modules so that mutated code is re-imported.
Installed packages are left loaded, even when the virtualenv sits inside the project directory
(uv's default `.venv`): anything under `sys.prefix`, `sys.base_prefix`, `site.getsitepackages()`,
`site.getusersitepackages()`, or a `site-packages` / `dist-packages` directory. Re-importing them
would break C extensions such as numpy, which CPython can load only once per process.

## Child process observation

Leela's mutation hook lives in the current interpreter. An exec, spawn or
forkserver child can load the original bytes from the same path; parent coverage,
a source hash and a passing child assertion do not prove mutated child execution.
An explicit fork can inherit mutated bindings, but this alone is not a general
child execution contract. Leela never forces fork, including on Python 3.14.

During each inner pytest session (collection, setup, call and teardown), Leela
observes public process-launch audit events and scopes a delegating observer around
`multiprocessing.process.BaseProcess.start`. The latter also observes warm
forkservers and Python versions whose internal multiprocessing spawn path lacks
a public launch audit event. The method is restored in `finally`. The audit hook
is installed once and remains inert outside observation scopes; it retains only
an event name, never command arguments, paths or environment values. Test-created
threads are included. Forked copies cannot update the parent's observation.

A launch **attempt** is enough to make an otherwise passing result unverified;
there is no claim to know which child imported which module. This intentionally
trades some genuine survivors for explicit, non-scoring errors. Direct assertion
failures (including checked child failures) and existing timeout handling are
unchanged. No source materialization, transport hook, isolation backend, new
status, schema, execution option or deadline change is introduced.

Limits: this is not a process sandbox or exhaustive child detector. Native
extensions bypassing Python launch APIs, remote workers, processes launched
before the session, retained references to the original multiprocessing start
method, custom start implementations and later detached activity may be
unobservable. Lack of a launch observation is not proof of child-free execution.
Parent-only coverage selection also remains unchanged: child-only lines may have
no covering tests and never reach the runner. These cases are separate from an
explicitly selected, passing child test whose mutant attempt is now unscored.
For behavior and accounting see [results](results.md#passing-tests-that-launch-children).
The [public reproduction and validation](investigations/3be19bda/implementation.md)
distinguishes the native result from the independently materialized cold oracle.

## Historical Python API

The terminal, HTML and JSONL distinguish assertion kills from timeouts. The historical
`RunResult.killed`, `MutantResult.status`, `mutants_scored` and `mutation_score`
count timeouts as kills. Timing observers retain legacy `status` and receive a
default-false `timed_out` flag. See [reports](reports.md) for wire formats and
[results](results.md) for failure confirmation rules.

Source references: [engine](../src/pytest_leela/engine.py),
[models](../src/pytest_leela/models.py), [runner](../src/pytest_leela/runner.py).
