# Execution model and Python API compatibility

[Documentation index](README.md) · [Project overview](../README.md)

### Clean baseline before any mutant

Before the first mutant, leela runs the selected tests once with no mutation applied, through
the same in-process path every mutant uses. If anything fails or errors there, the run aborts
with `leela: aborted: tests do not pass with no mutation applied (...)` and a non-zero exit,
and no mutants are scored. Without this check, a test that fails for an unrelated reason (a
fixture that cannot run in-process, a missing service) would score every mutant as killed.

### pytest-django

pytest-django blocks database access for the whole session and only restores it at
unconfigure, after leela has run. Leela lifts that outer block for the duration of its run
(through pytest-django's own `django_db_blocker.unblock()`), so database tests in the inner
sessions can open connections as they do in a normal run.

Django model and admin modules are never reloaded between mutants (unless one is itself a
`--target`), and neither is any project module they reference. Re-executing them registers
models and admin classes a second time, which Django rejects, and re-importing a module they
reference would split class identity (a kept model subclassing the old copy of a reloaded
mixin). The trade-off: if a model or admin module imports a function from your target at
module level, calls through that reference run the unmutated code, which shows up as a
survivor, never as a fake kill.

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

## Historical Python API

The terminal, HTML and JSONL distinguish assertion kills from timeouts. The historical
`RunResult.killed`, `MutantResult.status`, `mutants_scored` and `mutation_score`
count timeouts as kills. Timing observers retain legacy `status` and receive a
default-false `timed_out` flag. See [reports](reports.md) for wire formats and
[results](results.md) for failure confirmation rules.

Source references: [engine](../src/pytest_leela/engine.py),
[models](../src/pytest_leela/models.py), [runner](../src/pytest_leela/runner.py).
