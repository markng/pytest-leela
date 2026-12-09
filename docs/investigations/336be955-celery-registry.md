# Public Celery registry masking (336be955-0aac-424d-aace-02481cbbcfe5)

## First actionable evidence

Verified against public canonical `origin/main` at
`caf3ddd2885d66ebc1754dd67fe69af7b6c8b9bd`, fetched before changes and
rechecked after validation. Latest public release tag: `v0.25.3`
(`893483d055ae2f85ff2d72be54232f1accebff30`); main declares version 0.25.3.
No private application code was used.

With **Celery 5.6.3**, a finalized reused app and a synthetic named
`shared_task`, unchanged Leela executed the test once but reported the exact
`Is` → `IsNot` mutant as **survived**, `error=None`. Both baseline-first and
mutant-first replays reproduced this. The synthetic assertion is:

```python
assert predicate.apply(args=(None,)).get() is True
```

The original returns `value is None`; the mutant returns `value is not None`.
Celery's `_task_from_fun` returns an existing task when its name is already in
`_tasks`. Evicting Python modules alone cannot change that task's body.
Shared-task finalizers also retain the original function. An independent
control (without Leela's runner or adapter) confirms that the same-name
decorator keeps the first task, whereas an isolated task registry exposes the
mutated predicate. Disposable registry replacement is a **control**, not the
proposed production fix.

## Scoped fix

`src/pytest_leela/celery_state.py` wraps each inner baseline/mutation execution
before eviction through cleanup. It examines already-loaded Celery state;
it does not import Celery or finalize applications.

* Temporarily detach only task entries owned by modules being reloaded.
* Also recognize project functions retained by registrations after a previous
  run already evicted their module (important for dynamic discovery).
* Temporarily detach corresponding shared-task finalizer callbacks, so lazily
  finalized apps cannot reinstall a stale function during this run.
* Finally remove replacement entries/callbacks for those modules and restore
  exact previous objects. Include existing apps that deregister during the run
  and newly active apps, without finalizing any of them.
* Restore current/default app pointers. Do not clear whole registries, app
  configuration, result state, signals, or unrelated task registrations.

This targets serial in-process execution and ordinary Celery registration,
not running workers, concurrent task registration, arbitrary task side effects,
or general application-state rollback. It uses Celery's private registry and
finalizer internals, verified with 5.6.3; compatibility with other Celery
versions is not claimed by this investigation.

## Replay

All new pytest examples (including generated tests) use `pytest-describe`.
Install the optional test dependency explicitly; no dependency/version or CI
configuration changes are included:

```sh
python -m pip install -e '.[dev,django]' 'celery==5.6.3'
python -m pytest --collect-only -q tests/leela/describe_celery_registry.py
python -m pytest -q tests/leela/describe_celery_registry.py
```

Seven examples cover the independent control, no-Celery no-op, exceptional
cleanup/selectivity, and baseline-first/mutant-first with dynamic/precomputed
module discovery. Each real replay interleaves two normal baselines and two
**observed in-process kills**, with one executed test per mutant, the expected
call-phase killing test and `error=None`. It verifies prior task and callback
identities, custom task state, a second finalized app, an unfinalized app,
registry identity, app pointers and memory configuration. Driver:
`tests/leela/fixtures/celery_registry_replay.py`. Only `memory://`,
`cache+memory://`, and eager execution are used: no worker, network broker,
paid provider or downstream project is involved.

## Validation and handoff

* Initial focused runner/registry checks: **239 passed**.
* One full suite run on Python 3.13: **1,796 passed** (before the subsequent
  dynamic-discovery fix and additional replay cases; not rerun broadly).
* Final focused runner + Celery checks on Python 3.13: **228 passed**.
* Final Celery examples on Python 3.12 / pytest 7.0.0, using the existing CI
  warning policy: **7 passed**.
* Final Celery examples on Python 3.14: **7 passed**.
* Strict mypy: passed; existing CI flake8 error selectors on touched Python:
  passed; `uv lock --check`: passed; `git diff --check`: passed.

Scoped branch: `fix/336be955-celery-registry`. HTTPS publication was attempted
but the checkout has no GitHub credentials (`could not read Username`). Thus
no hosted CI or PR status is claimed. Preserve the verified incremental Git
bundle and logs under `.tools/artifacts/336be955/` for an authorized publisher.
After importing the bundle, publish this branch and run the unchanged existing
PR workflow; explicitly install Celery 5.6.3 for the focused replay above,
since Celery remains optional. Do not merge without reviewing those results.

No held PR, opt-in proposal #107, version, lockfile, release configuration or CI
gate was changed. The `pytest-describe` convention in `AGENTS.md` also applies
to replayed or follow-up changes before publication.

## PR #108 CI follow-up (exact base ef52d2b)

This follow-up is **tests only**, plus this evidence: production design remains
pending review. No production source, dependency, lockfile, CI gate, version,
merge or release change is included.

The public checks API for `ef52d2bafb37f5669f8539786a2290c6d68d8ada`
shows both build matrix jobs failed in run `48295350820`; lockfile and
pytest-floor passed. Downloading job logs from this checkout returned HTTP 403,
so the three exact remaining sites supplied with the ticket were replayed
locally rather than claiming access to those logs.

Added six synthetic `pytest-describe` examples in
`tests/leela/describe_celery_registry.py`:

* Loaded/evicted module crossed with project/unrelated filename: rediscover
  only evicted project functions retained by a task method and a finalizer;
  detach their entries/callbacks during the run, then restore exact identities.
* Restore an owned entry even if the run never replaces it.
* Restore an unrelated prior entry when its name was temporarily reused by an
  owned task, preserving registry identity and unrelated entries.

On Python **3.13.13 and 3.14.5**, each exact single mutant was independently
executed through `run_tests_for_mutant` after a clean passing baseline:

| Site | Mutation | New behavioral killing example |
| --- | --- | --- |
| 50:20 | `NotIn` -> `In` | `it_only_rediscovers_evicted_project_functions[project-path-evicted]` |
| 94:27 | `Or` -> `And` | `it_only_rediscovers_evicted_project_functions[project-path-evicted]` |
| 94:42 | `In` -> `NotIn` | `it_restores_prior_entries_when_either_ownership_or_name_was_touched[replaced-unrelated]` |

Every result was `killed`, with `error=None` and a verified killing test.
No combined mutation or production-file editing was used for this proof.

Additional local results:

* Full ordinary suite: **1,804 passed** on each Python version, with optional
  Celery 5.6.3 installed for the real synthetic replay.
* Focused collection: **13 examples** on each version.
* Strict mypy: passed on both; existing flake8 error selectors: passed on both
  (local `.tools/` runtime/artifacts excluded, no tracked source excluded).
* Focused `celery_state.py` Leela self-check: **18/18 killed**, 2 type-pruned,
  on both versions. Also **18/18 killed** on 3.14 after uninstalling optional
  Celery, matching ordinary CI dependencies (8 passed, 5 optional skips).
* `uv lock --check` and `git diff --check`: passed.

The full repository-wide mutation fanout has **not** been rerun locally, and
no new hosted green CI result is claimed. Native publication must trigger and
inspect the existing unchanged PR workflow before declaring CI complete.

Normal HTTPS push to the existing branch was attempted but credentials are
unavailable (`could not read Username`). Recoverable follow-up bundle, exact
replay script, validation logs, and publisher instructions are saved under
`.tools/artifacts/336be955/`. Use the existing PR branch only; do not merge,
release, change production design, bypass checks, or publish unrelated work.
The `pytest-describe` contributor convention continues to apply.
