# Results and verdicts

[Documentation index](README.md) · [Project overview](../README.md)

Terminal, HTML and JSONL reports distinguish four verdicts:

| Status | Meaning | Counts toward the score |
|---|---|---|
| **killed** | A call-phase test failure, or a setup/teardown/collection/import failure confirmed by a passing clean control and recurrence of the same failure under the mutant | yes |
| **timeout** | Runner deadline without an already recorded call-phase failure | no |
| **survived** | Tests ran and all of them passed, with no child process launch observed during the attempt | yes |
| **error** | No trustworthy verdict: an inconclusive setup/teardown/collection/import failure, pytest crash, deliberate skip/exit, abnormal exit without a test failure, zero tests run (for example everything skipped), or passing tests with unverified child mutation visibility. An inconclusive error may have zero **or positive** call-phase `tests_run` | no |

The displayed score is `killed / (killed + survived)`; timeouts and errors are excluded.
The [historical Python API](execution.md#historical-python-api) still counts
timeouts as kills; admission, gating and exit decisions are unchanged.

Errors are listed separately, with their
reason, in the terminal report, the HTML report and the JSON output, and they fail the session
unless `fail_on_error = false`. An error means leela could not tell whether your tests catch the
mutant, so it is reported as neither a kill nor a survival.

### Passing tests that launch children

An otherwise passing mutation attempt that launches a process reports **error**
with `child mutation visibility unverified`, not **survived**. The parent import
hook does not prove what the child executed. This uses the existing non-scoring
error status, existing report schemas and existing `fail_on_error` setting
(default `true`); there is no new CLI mode. Tests run and their IDs remain in the
result. Ordinary call failures, confirmed non-call failures, deadlines and earlier
runner errors keep their existing handling.

This policy is conservative: unrelated subprocesses, failed launch attempts,
children that only consume mutated parent values, and even a cooperating child
whose assertions pass cannot establish a survivor under this contract. A launch
is not proof that the child missed the mutation, either. Leela does not yet verify
child execution or propagate mutations. See [process observation and its limits](
execution.md#child-process-observation) before interpreting these errors.

### Failure confirmation

The initial clean baseline proves only that the selected tests passed before mutation.
A setup, teardown, collection or import failure without a call-phase failure is initially
inconclusive, even if earlier tests passed. Leela runs at most **one clean unmutated control**
through the same selection and, only if that passes, **one additional mutant confirmation**.
It counts a kill only when the actual phase, node, exception identity/message and meaningful
visible chained cause recur. A failed control, different failure, surviving confirmation or
insufficient exception evidence remains **error**, with the original and control/confirmation
diagnostics. Ambient or flaky failures therefore do not automatically kill unrelated mutants.
These are bounds on attempts, not a hard wall-clock execution limit or perfect proof against
all nondeterminism.

This check preserves genuine mutation-caused target imports and test-module collection
failures, including module-level assertions such as `assert calc.RATIO == 5`; the killing
nodes name the files that failed to collect. A conftest's own check failing **during
collection** can also kill after this confirmation. Before the session starts, a failed
conftest import is eligible when the mutated target itself raised during import; a conftest's
own check without such a target import failure remains an error. A conftest that catches an
error and calls `pytest.exit()` or `pytest.skip()` remains an error, not a confirmed kill.

If a test caught the import error and the suite completed green, the mutant **survived**: no
test noticed it. If the mutant made the tests skip themselves (a module-level `pytest.skip`, a
`skipif` marker, or a conftest or test module that skips or calls `pytest.exit()` at import),
the mutant is an **error**: no test ran.

Known limits of these rules:

- **A module that can only be imported once per process.** If a test module imports something
  that refuses to load twice (for example it raises when a process-global registry is already
  installed), every re-import fails to collect. Through `pytest --leela` the outer session has
  already imported it, so the clean baseline fails and the run aborts. When `Engine.run` is called
  directly with `use_coverage=False` and a test directory, the baseline may be the first import
  and pass. Later re-import failures also fail the clean per-mutant control: those mutants
  are inconclusive **errors**, commonly with `tests_run: 0`, excluded from the score. Leela
  does not make non-idempotent registration safe to repeat in-process.
- **A deliberate exit hides every kill not yet reported.** When a conftest or a test module
  catches the target's import error and calls `pytest.exit()`, the inner run ends there and the
  mutant is an **error**. Tests run only after collection, so no test failure is ever reported,
  including a test that imports the target inside its body; nor is a sibling module's collection
  failure that pytest would have reached after the exit. A module that already failed to
  collect before the exit stops the run first (`-x`) can still kill after same-failure
  confirmation.
