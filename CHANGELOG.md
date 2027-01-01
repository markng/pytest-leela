# Changelog

## 0.27.0 — 2027-01-01

### Added

- Add an optional local watcher and an opt-in, read-only local stdio MCP
  resource for mutation feedback. Neither starts by default.

### Fixed

- Skip proxy objects that mimic modules or cached functions during cache
  discovery. This prevents startup failures with CFFI libraries. (#139)
- Apply a measured Django startup allowance only to isolated mutant trials.
  (#140)

## 0.26.6 — 2027-01-01

### Fixed

- Include tests that hit warm LRU caches when selecting tests for mutations
  in the cached function. (#110)
- Run the selected suite for import-time mutations so later consumers of
  module state can detect changes. (#130)

- Refresh Django model-signal registrations owned by reloaded project modules
  during in-process runs, preventing duplicate baseline deliveries and stale
  receiver bodies masking mutations. Restore the caller's registrations after
  each run, without repeating app startup or changing unrelated receivers.
- Isolate registered Django model and admin targets in fresh interpreters.
  This prevents failed imports and stale model identities from changing
  later verdicts, at the cost of process startup per trial.

## 0.26.5 — 2026-12-30

### Fixed

- Report passing tests that launch an observed child process as unscored
  errors when the child’s mutation visibility cannot be verified. Previously
  these attempts could appear as survivors. This may increase error counts
  for suites that launch subprocesses. (#133)

## 0.26.4 — 2026-12-11

### Fixed

- Restore distribution discovery after in-process pytest sessions first import
  `importlib_metadata`, so repeated sessions still discover pytest-describe's
  nested examples. Preserve the caller's preloaded discovery state. (#125)

### Verification

- Characterize nested, parametrized pytest-describe selection and private
  aliases for imported production functions; defaults are unchanged. (#124)

## 0.26.3 — 2026-12-11

### Fixed

- Select the tests that execute a multiline conditional’s guard even when the
  guard is below the expression’s first line. This avoids reporting a false
  survivor when an omitted test would catch the mutation. (#122)

## 0.26.2 — 2026-12-10

### Fixed

- Preserve intentionally retained Django registry modules and the modules their
  package ancestors reference during in-process pytest runs. This prevents false
  failures caused by loading a second copy of a class used by the unchanged
  baseline. (#115)

## 0.26.1 — 2026-12-09

### Fixed

- Report observed pytest test-worker concurrency separately from Leela's mutation workers using supported pytest hooks. Leave `pytest.main` unchanged and report unknown when a nested run cannot be observed. (#109)

### Verification

- Add bounded release-conformance probes and regression tests. (#112)

## 0.26.0 — 2026-12-09

### Added

- Add the opt-in `dict_value` mutation category: replace one direct nonempty
  string value in a dictionary literal with `""`, using its exact AST span.
  Keys, expansions, computed values and dictionary comprehensions are excluded.
  Default operators are unchanged. Explicit `all` includes `dict_value`, so
  all-operator runs can have a larger score denominator and a different score.
  This ships the previously proposed operator from #107; the historical review
  proposal's review-only/no-release wording no longer describes release status.

### Fixed

- Automatically refresh Celery tasks owned by modules being reloaded during each
  in-process baseline or mutation run, including retained project registrations.
  Temporarily detach matching tasks and shared-task finalizers, then restore
  prior task/callback identities and current/default app pointers on cleanup.
  Preserve unrelated registrations without importing Celery, finalizing apps or
  clearing whole registries. Verified with optional Celery 5.6.3; this is scoped
  serial in-process handling, not worker/concurrent-registration support or
  general application-state rollback. (#108)

### Documentation

- Document the offline Leela conformance suite, its local command and evidence
  boundaries; external PyMutBench behavior remains unmeasured. (#106)

This release is based on combined public main
`6f66730a4278eeea25f23cdb1b9fa936d1ab0272` (#107 and #108 included).
#109 and #110 are not included.

## 0.25.3 — 2026-12-09

### Fixed

- Identify generated nested arithmetic mutation sites by their full AST span,
  so expressions such as `a + b + c` mutate only one operator at a time.
  Type enrichment and ordering hints distinguish the same sites. Preserve legacy
  ordering hints for unchanged no-span sites without reusing potentially
  conflated arithmetic hints. (#104)
- Keep timeouts distinct from assertion kills in shard receipt totals, preserving
  receipt correctness and legacy join compatibility. (#92, #100)

### Changed

- Rewrite the README with a working quick start and focused documentation guides;
  use a concise package description on PyPI. (#93)

## 0.25.2 — 2026-12-08

### Fixed

- Preserve the interpreter's original `__main__` module during project-module
  isolation so cold debugger startup can import it through `rlcompleter`.
  Ordinary project dependencies referenced by the entry point remain eligible
  for eviction in both full-scan and precomputed isolation. (#90)

## 0.25.1 — Unreleased

### Fixed

- Prevent false mutation survivors when Django registry retention keeps package
  parents alive: automatically attached test and application children are no
  longer treated as intentional initializer dependencies. Preserve real
  initializer references, transitive registry dependencies and model identity,
  with conservative retention when initializer source is unavailable. (#88)
- Resolve filesystem aliases when protecting interpreter-owned module bindings
  (including Homebrew/macOS paths), and correctly handle project checkouts
  beneath directories named `site-packages` or `dist-packages`. (#77)

## 0.25.0 — Unreleased

### Changed

- **JSONL writers now always emit schema v2**, for both serial and sharded
  runs. Consumers must support v2 before upgrading: `timeout` is a distinct
  verdict, and there is no v1-write fallback or `--leela-jsonl-format` switch.
  The shard reader still accepts legacy v1 and mixed v1/v2 files with valid
  receipts; v1 cannot express `timeout`. Receipt provenance and completion
  verification are unchanged. (#81)
- Terminal, JSON and HTML summaries distinguish timeouts from assertion kills;
  the displayed score is kills / (kills + survivors), excluding timeouts and
  errors. A prior call-phase failure remains a kill; a deadline-generated
  failure report is not assertion evidence. Historical Python API status,
  mutation-score and receipt/gating semantics still count timeouts as kills;
  this reporting change does not change admission or exit policy. (#81)

### Fixed

- Back up cooperative mutant deadlines with a main-thread POSIX interval-timer
  interrupt for blocked tests, preserving caller-owned alarms and restoring the
  previous signal handler. Unsupported platforms, non-main threads and existing
  alarms retain the cooperative fallback; this is not universal hard process
  isolation. (#80)
- Apply package `__init__.py` mutations to the canonical package identity,
  preserving relative imports, parent/child bindings and standalone initializer
  mutation identity. Regression coverage compares real serial and sharded
  initializer execution and retains both package and standalone cases.
  (#82, #83, #84)

### Added

- Bounded selection traces via `--leela-selection-trace` and
  `--leela-selection-mutant` with a sealed shard plan. Run ordinary tests and the
  clean baseline, validate the plan and write selected test IDs and provenance,
  then stop before mutant dispatch. The `executed: false` sidecar is diagnostic,
  not a verdict, completion receipt or evidence of historical run parity. (#78)

## 0.24.2 — 2026-12-06

- Fix stale child-module references on retained application packages when Leela
  clears modules for re-import. Detach only the exact evicted child binding,
  preserving runtime and third-party package bindings. This prevents baseline
  failures caused by imports reusing stale children. (#75)

## 0.24.1 — 2026-12-04

- Preserve Django registry parent packages while clearing project modules, so
  re-imported children keep the same parent/child module identity.
- Stop repeated traversal of referenced-module cycles while retaining transitive
  dependencies needed by the Django mutation baseline.

## 0.24.0 — 2026-12-04

- Replace the experimental ordering flag with `--leela-optimize-order` (no alias).
  Try the last fresh call-phase killing test for the same stable mutation first,
  if still selected, then retain timing ordering. Persist bounded advisory hints
  in the checkout's pytest cache; never cache verdicts or skip execution.
  The terminal and HTML reports say whether optimization was enabled. Existing
  v1 hints are not reused; seed v2 before measuring a warm run.

- Optimize-order tries cheaper covering files first within fixture-safe sibling
  groups, then cheaper tests within their existing collector groups.

- `--leela-optimize-order` no longer runs an additional clean check for call-phase
  kills after reordering. Callers must ensure their selected tests are
  order-independent: order-dependent failures can inflate the mutation score.
  The default order and controls for inconclusive failures are unchanged.

## 0.23.1 — 2026-11-27

- Label the serial in-process pytest dispatch model without implying that
  pytest worker concurrency was measured.

## 0.23.0 — 2026-11-27

- Add experimental opt-in mutation shards with a shared plan, complete shard
  receipts, and result verification. Serial execution remains the default.

## 0.22.1 — 2026-11-27

- Show the effective fast-first ordering label in saved HTML reports, matching
  the terminal summary. JSONL v1 and mutation behavior are unchanged.

## 0.22.0 — 2026-11-27

- Add experimental, default-off `--leela-fast-first` ordering for covering tests.
  At introduction, reordered call-phase kills required a clean verification
  run. The terminal summary reports its state.

## 0.21.0 — 2026-11-26

### Added

- Export Leela’s mutation-testing guidance with `pytest --noconftest --skill`.
  It prints a Markdown skill for coding agents without collecting tests. (#56, #58)

## 0.20.0 — 2026-11-26

### Added

- Report whether mutation execution was serial or no mutants ran. CPU affinity
  and outer pytest worker settings are shown separately from the observed
  mutation concurrency. (#54)

## 0.19.0 — 2026-11-25

### Added

- The Boolean operator category can negate a bare comprehension filter
  (name, attribute, or call) in list, set, and dict comprehensions and
  generator expressions. Only the selected filter changes; other filters,
  generator clauses, and evaluation order are preserved. (#51)

## 0.18.0 — 2026-11-24

### Added

- The Boolean operator category negates bare `while` predicates (names,
  attributes, and calls), preserving the loop body, `else`, and
  per-check evaluation. Existing timeout behavior is unchanged. (#49)

## 0.17.0 — 2026-11-24

### Added

- The Boolean operator category negates bare assertion predicates (names,
  attributes, and calls). It leaves assertion messages and existing
  compound-expression mutations intact. (#47)

## 0.16.0 — 2026-11-24

### Added

- Optional HTML reports show each mutant's full runner wall time alongside
  the existing inner elapsed time. The new value includes control and
  confirmation and matches the JSON Lines measurement. (#45)

## 0.15.0 — 2026-11-24

### Added

- The opt-in `assignment` operator can replace the RHS of chained assignments
  with `None` when all targets are names. It emits one mutant per RHS and
  skips any mixed or destructuring targets. (#43)

## 0.14.0 — 2026-11-24

### Added

- Stream one versioned, flushed JSON Lines record per completed mutant
  with `--leela-jsonl PATH`. Records expose stable run-local identity,
  location, operator, verdict, and full runner wall time. (#41)

## 0.13.0 — 2026-11-24

### Added

- The opt-in `assignment` category replaces the RHS of a simple name
  assignment or annotated initializer with `None`. The target and
  annotation are preserved. Defaults are unchanged. (#39)

## 0.12.0 — 2026-11-24

### Added

- The opt-in `decorator` category removes one decorator at a time from
  functions, async functions, or classes. Each stacked decorator has its
  own mutant at its expression's starting line. Defaults are unchanged. (#37)

## 0.11.3 — 2026-11-24

### Fixed

- When `--diff` finds no mutation candidates, the terminal summary now shows
  `N/A (nothing to test)` instead of a numeric `0/0` score. The warning,
  exit status, JSON and HTML are unchanged. (#35)

## 0.11.2 — 2026-11-24

### Fixed

- The default `boolean` category now negates bare `if` and `elif` predicates
  such as `flag`, `obj.flag`, and `check()`. Leela reports surviving mutations
  when tests do not distinguish the two branch outcomes. Complex predicates
  keep their existing operators; `while`, `assert`, and comprehension filters
  are unchanged. (#18, #33)

## 0.11.1 — 2026-11-23

### Fixed

- Apply each import-hook mutant only to its intended module and source file.
  Separate modules at the same source coordinates no longer share a mutation
  and can report independent results. If an import uses the same dotted name
  but resolves to a different source file, that file is left unmutated.
  Alternate paths to the intended file still work for the intended module. (#25)

## 0.11.0 — 2026-11-23

### Added

- Print a UTC-stamped completion line for each mutant, with its ID,
  location, mutation, verdict, and wall time. The duration covers the
  whole runner call, including any control and confirmation runs. The
  terminal summary lists up to five slowest completed mutants, including
  when output is piped. The HTML report's per-mutant elapsed time is
  unchanged. (#26)

## 0.10.0 — 2026-11-22

### Added

- Print UTC timestamps, the current mutant and completed counts while
  mutation testing runs, including when output is piped.

### Fixed

- Give the mutation loader precedence over pytest's assertion rewriter
  before initial conftests. Marked targets no longer silently test
  unmutated code on that path; non-target assertion rewriting is unchanged.
- Confirm mutation-caused setup, teardown, collection, or import failures
  against an unmutated control and a repeated run. Uncertain failures are
  errors, not kills. Terminal, JSON, and HTML reports show the evidence.

## 0.9.0 — 2026-10-14

### Fixed

- **The clean baseline reads current local source, tests and helpers.**
  Timestamp bytecode caches could reuse stale code after a same-size edit
  with an unchanged mtime, accepting a failing baseline and running mutants.
  Leela now removes only the project's source and assertion-rewrite caches
  before coverage and the unmutated baseline, leaving installed packages alone.

- **Installed packages in a virtualenv inside the project are no longer
  evicted between mutants.** Leela evicted every module whose `__file__`
  sat under the cwd (and, before a run, everything under the temp dir).
  With uv's default `.venv` inside the project that included third-party
  packages, so C extensions such as numpy failed to re-import with
  `ImportError: cannot load module more than once per process`. That
  crash was scored as a **kill**, so every mutant reported killed,
  including mutants no test caught. Eviction now skips anything under
  `sys.prefix`, `sys.base_prefix`, `sys.exec_prefix`,
  `site.getsitepackages()`, `site.getusersitepackages()` or a
  `site-packages` / `dist-packages` directory, while still evicting the
  project's own modules so mutated code reloads.

  **Scores reported by earlier versions may be inflated** for projects
  whose virtualenv lives inside the project directory. Re-run to get an
  honest number.

- **Database tests under pytest-django can run inside leela's inner
  sessions.** pytest-django blocks DB access at configure time and only
  restores it at unconfigure, which is after leela runs. Each inner
  session's `DjangoDbBlocker` recorded that outer blocking wrapper as the
  "real" `ensure_connection`, so `django_db_blocker.unblock()` could
  never reach the database: every DB test errored in setup, and each
  setup error was scored as a **kill**, including for mutants no test
  could detect. Leela now lifts the outer block (via pytest-django's own
  `unblock()`) while it runs. Scores from earlier versions on
  pytest-django projects with DB tests may be inflated.

- **Django model and admin modules are no longer reloaded between
  mutants.** Re-executing them re-registered models ("Reloading models is
  not advised") and admin classes (`AlreadyRegistered`), and re-entered
  import cycles that only resolve in Django's app-loading order. Any
  project module they reference is kept too, so a kept model never ends
  up subclassing a stale copy of a reloaded mixin.

- **The summary no longer reports a negative "pruned by type analysis"
  count.** A typed rule can add operators the untyped rule lacks (int
  `+` gains `//`), and `count_pruned` subtracted list lengths, so such
  points counted as negative pruning ("-1 pruned"). It now counts only
  untyped mutations the typed rule dropped.

- **Under `--diff`, the summary's candidate, pruned and type-enrichment
  counts cover only the changed lines.** They counted every mutation
  point in the target files while only changed-line mutants ran ("159
  candidates" for 88 tested). The diff filter now applies before type
  enrichment, counting and generation.

### Added

- **Clean baseline before any mutant.** The selected tests run once with
  no mutation applied, through the same in-process path as every mutant.
  If anything fails or errors, the run aborts with a message naming the
  failing tests and a non-zero exit, instead of scoring every mutant as
  killed.

- **A third mutant status, `error`.** A mutant whose inner run crashed,
  exited abnormally (usage error, nothing collected, interrupted) with no
  test failure or collection failure, or ran zero tests, was previously
  reported as killed (crash) or **SURVIVED** (`tests_run: 0`). It is now
  an error: reported with its reason in the terminal, HTML and JSON
  reports, excluded from the mutation score, and failing the session by
  default. `MutantResult` gains `error` and a `status` of `"killed"`,
  `"survived"` or `"error"`; `RunResult` gains `errors` and
  `mutants_scored`. Timeouts remain kills.

- **A test module that fails to collect under the mutant is a kill.**
  The clean baseline shows it collects unmutated, so the failure is the
  mutant's doing: the target raising at import, or a test module's own
  module-level check failing. Those modules are the killing tests.
  `MutatingLoader` records exceptions raised by the mutated source, and a
  conftest that fails to import because of one is a kill too. A
  conftest's own failing check, or a conftest or test module that calls
  `pytest.exit()` at import, is an `error`: it is not attributed to the
  mutant. So is a conftest collection hook that calls `pytest.exit()`;
  the error names the node being collected. Error text renders each
  collection failure as `path: Type: message`. A run that
  stays green or empty is not a kill: an import caught by the test is
  SURVIVED, and a module-level skip, a skip marker or a conftest that
  skips is an `error`, because no test ran. A conftest raising `Skipped`
  at import no longer crashes the whole leela run: `Skipped` is a
  `BaseException`, outside what inner runs caught.
  0.8.0's verdict for a mutant that broke the target's import depended
  on the layout. With the virtualenv and the temp dir outside the
  project, it was SURVIVED with `tests_run: 0`. With the virtualenv
  inside the project, re-importing installed packages could crash the
  inner run, and the mutant was KILLED as `<crashed>`, a verdict
  indistinguishable from leela failing to test it.

- **`--leela-benchmark` no longer raises `TypeError`.** It called the
  target-discovery helpers without the `python_files` patterns they
  require.

- **The `django` extra requires `pytest-django>=4.10`.** 4.10 is the
  first release whose `pytest_unconfigure` restores the session's
  database block, which leela's nested sessions depend on.

- **`fail_on_error` option** in `[tool.pytest-leela]` (default `true`).
  Set it to `false` to keep errored mutants from failing the session.

## 0.8.0 — 2026-06-10

### Added

- **Working-tree diff support in `--diff` mode.** `git diff base...HEAD`
  (three-dot) only spans committed history, so `--diff HEAD` against
  uncommitted edits previously produced an empty diff, 0 mutants tested,
  and a silent exit 0 — a hollow quality gate. `changed_files` and
  `changed_lines` now take the **union** of the committed range
  (`base...HEAD`) and the working-tree/index diff (`base`, two-dot), so
  `--diff HEAD` captures staged and unstaged edits, and `--diff main`
  continues to capture all commits since main.

- **Zero-mutant warning when `--diff` is active.** `RunResult` gains a
  `diff_base` field. When `--diff` is active and `mutants_tested == 0`,
  `format_terminal_report` emits a prominent `WARNING` so operators know
  the gate produced no signal rather than silently passing. (Zero mutants
  on a full non-diff run is still silent — that is expected for empty
  codebases.)

- **Monorepo repo-root path normalization.** Git reports file paths
  relative to the repository root, but pytest's cwd may be a
  subdirectory. A new `_get_repo_root()` helper resolves git-reported
  paths against the real repo root rather than cwd, preventing
  double-subdir corruption (e.g. `services/api/services/api/x.py`).
  `_parse_diff_hunks` gains an optional `repo_root` parameter; callers
  that pass diff text directly continue to work with the cwd-relative
  fallback.

- **Mutation-hardening tests for `git_diff`.** All 41 mutations in
  `git_diff.py` are now killed (100%), up from 32/42 (76.2%) before
  this release. New test scenarios cover the union-branch paths,
  `_get_repo_root` success/failure pins, and the zero-mutant warning
  firing condition.

## 0.7.1 — 2026-04-27

### Fixed

- **`MutatingLoader` now populates `__file__`, `__loader__`, and `__spec__`
  before executing mutated source.** Previously, any target module that
  referenced `__file__` at module scope (e.g. `BASE_DIR = Path(__file__).resolve().parent`
  in Django settings, asset path lookups via `Path(__file__).parent / 'static' / ...`,
  or `pkg_resources.resource_filename(__name__, ...)`) raised
  `NameError: name '__file__' is not defined` during the mutated import.
  The harness counted that import failure as "no test killed this mutant"
  and reported a false-positive **SURVIVED**, even when the existing tests
  would have caught the mutation. The loader now mirrors the attribute
  population that `importlib._bootstrap_external.SourceFileLoader` performs
  via `_init_module_attrs`. Reported and root-caused in
  pith-task `0b048dd4-ac87-4e22-9c8b-789ae2b1bebb`.

  Mutants that were silently absorbed as SURVIVED on `__file__`-using
  modules will now flip to KILLED — the tests were always correct; only
  the harness was reporting wrongly. Downstream projects that introduced
  workarounds to dodge this bug (e.g. extracting `__file__`-touching
  code into helper modules, or routing asset lookups through framework
  finders solely to avoid the false positives) can revert those
  workarounds in a follow-up — they are no longer load-bearing for a
  green leela run.
