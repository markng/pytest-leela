# P8: repeated Django test database naming

Ticket: `a9b31d3e-4574-465e-b20b-7a9069632c80`.
Canonical base: `faec6398ff402c4891362944103e2f39d7077744` (Leela 0.26.2).

## Finding and exact ownership

**Reproduced without Leela.** This is pytest-django's reuse lifecycle, combined
with Django's mutable database configuration, not the retained model registry
fix. No Leela runtime change or new release is justified by this reproduction.
All `src/` files, production deadlines and CI workflows remain unchanged.

With pytest-django **4.14.0**, `pytest_django.fixtures.django_db_setup` calls
Django `setup_databases(keepdb=True)` for `--reuse-db`, but skips its entire
`teardown_databases` call on exit. Django's
`django.db.backends.base.creation.BaseDatabaseCreation`:

1. `_get_test_db_name()` returns explicit `TEST.NAME`, otherwise `test_ + NAME`.
2. `create_test_db()` changes both `settings.DATABASES[alias]['NAME']` and the
   live `connection.settings_dict['NAME']` to that test name.
3. `destroy_test_db(old_database_name, keepdb=True)` **would restore both names
   without dropping the database**, but pytest-django's reuse path never calls it.

Thus the *next in-process pytest session* derives its name from the previous
session's test name. This is not a Leela module-eviction or model-class identity
leak. The direct driver disables plugin autoload, loads only pytest-django and
pytest-describe, and asserts no `pytest_leela` module was imported.

The observed exception is Django's PostgreSQL backend
`DatabaseWrapper.get_connection_params()` raising `ImproperlyConfigured` for
an overlong name before libpq connects. PostgreSQL's identifier maximum is 63
bytes; the reduction uses ASCII so bytes and characters coincide. Do not infer
that a PostgreSQL server rejected a CREATE statement from this exception alone.

## Synthetic comparison

Only a local disposable PostgreSQL **17.6** cluster was used, listening on a
private Unix socket with **TCP disabled**. No private repository, application
settings/data, credentials or external production database was accessed.
The project has no installed apps, one `SELECT 1` test, and `answer() -> 42`.
Each case runs four sessions in one subprocess. All generated tests use
pytest-describe. The mutant is the native return-to-`None` mutation, not a
hand-edited source file.

| Configuration | Direct repeated `pytest.main()` | Leela repeated baseline | Native mutant |
|---|---|---|---|
| Derived + reuse | pass, pass, setup error, setup error | same | killed, killed, error, error |
| Explicit short `TEST.NAME` + reuse | 4 passes | 4 passes | 4 assertion kills |
| Derived + fresh | 4 passes; original NAME restored | same | 4 assertion kills |
| Explicit + fresh | 4 passes | 4 passes | 4 assertion kills |
| Derived + reuse + caller restoration | 4 passes | 4 passes | 4 assertion kills |

Starting NAME is 50 ASCII bytes. The reuse-derived clean sessions attempt names
of length **55, 60, 65, 70**. A clean run after the first error fails too.
For mutants the last two results are correctly **errors, not kills**:
Leela's ordinary causal control also fails, consuming another setup attempt;
mutation-attempt candidates are consequently 55, 60, 65, 75 bytes, with final
NAME lengths 55, 60, 70, 80. The error says `control run also failed`.
No control, gate, timeout or qualification policy was weakened.

`PYTEST_ADDOPTS=--reuse-db` supplies reuse consistently to direct and inner
sessions. Leela clears **ini** `addopts` for inner runs; relying solely on an
outer CLI flag or ini entry would not establish this same comparison.

## Smallest effective remedy

Give the synthetic/test environment a short, dedicated explicit test name:

```python
DATABASES['default']['TEST'] = {'NAME': 'test_synthetic_stable'}
```

Merge `NAME` into an existing `TEST` dictionary rather than discarding other
options. Use a test-only name, never a production database name. Leave room for
pytest-django tox/xdist suffixes, and use distinct names per parallel worker.
This bounds naming but does not restore the original NAME after reuse; the
characterization asserts that distinction. Removing `--reuse-db` also works
but forfeits database reuse.

For an embedding caller needing the original names after each pytest main,
snapshot **before** the call and, in `finally`, close each affected connection
and restore both settings and connection NAME. The `restored` cases measure
that alternative; it is not a generic promise to restore all Django state.
Do not repeatedly strip `test_` prefixes: legitimate names may start with them.
The upstream lifecycle remedy is teardown with `keepdb=True` plus restoration
on setup failure, not shorter prefixes or larger timeouts.

## Reproduction and validation

[Characterization](../../tests/leela/describe_django_database_lifecycle.py) and
[subprocess driver](../../tests/leela/fixtures/django_database_replay.py).
Default tests use file-backed SQLite with **only** `_get_test_db_name` rebound
to the base implementation. These isolate the real shared setup/teardown
lifecycle but are not claimed as PostgreSQL limit tests. The opt-in cases use
the unmodified PostgreSQL backend and real SQL. Run these serially, never
against an existing/shared cluster:

```sh
python -m pip install -e '.[dev,django]' 'psycopg[binary]'
python -m pytest --collect-only -q tests/leela/describe_django_database_lifecycle.py
python -m pytest -q tests/leela/describe_django_database_lifecycle.py
# Start a private disposable cluster: role synthetic, trust local auth,
# pg_ctl ... -o '-k /absolute/private/socket -h "" -p 55439' start
LEELA_TEST_PG_SOCKET=/absolute/private/socket python -m pytest -q -s \
  tests/leela/describe_django_database_lifecycle.py
# Stop and discard the entire cluster afterwards.
```

Measured on CPython 3.13.18, pytest 9.0.3, pytest-describe 3.1.0,
pytest-django 4.14.0, psycopg 3.3.10, with locked Django 6.1.2 and separately
Django 5.2.20:

- Source and actual PyPI 0.26.2 wheel: **36 passed each**, including real PG.
- Django 5.2.20 comparison: **36 passed**; retained registry cases **11 passed**.
- Runner/engine/reporting plus retained registry regression: **303 passed**.
- Complete ordinary collection in four disjoint file batches: **1849 passed,
  25 skipped**, matching **1874 collected**. Two monolithic attempts were
  terminated by the command harness deadline, not reported as passing runs.
- Python 3.12 / pytest 7.0.0, warnings-as-errors with the CI exceptions:
  characterization and retained registry **29 passed, 18 skipped** (no PG).
- Lock check, project syntax/undefined-name lint, mypy and distribution metadata
  checks passed. Lint excludes local `.venv`/`.private`, not project files;
  the first literal `flake8 .` also linted dependency code and failed there.

An initially unpinned auxiliary environment selected pytest 9.2.0 and
pytest-describe 3.2.0: the new 36 cases passed but the pre-existing serial
registry test got an inner pytest USAGE_ERROR. Pinning pytest/describe to the
lock versions made all 11 retained cases pass with Django 5.2.20. That separate
new-dependency compatibility observation is not hidden or relabeled as this
naming bug; controller CI remains required.

The public PyPI wheel SHA256 is
`33f2545d29001f246d317e6493d9d1f58df15b820b417c725373df2c9cc3f0fd`;
all its Python source modules are byte-identical to canonical source.

## Delivery boundary

The early ownership trace was committed before implementation. Source bundle,
wheel, synthetic project snapshots and raw logs are retained under the ignored
`.private/delivery/`. This guest exposes only shell access to a disposable
checkout; origin is a controller-local bundle path, not a writable remote.
No controller publication tool or GitHub credentials are exposed here. Hand
the incremental bundle and PR text to the existing authorized GitHub owner
route; do not replace origin, search for credentials, or claim a PR/CI/release
that has not happened. This is a ready-for-review characterization/docs change,
not a proven Leela fix requiring a version bump or qualification rerun.
