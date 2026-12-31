# Experimental structural probes and survivor-first screening

## Usage and contract

```sh
# Default behavior is unchanged: no structural probes and no deferral.
python -m pytest --leela --target src
# Exhaustive reference: add probes, but still execute every eligible fine mutant.
python -m pytest --leela --target src --leela-coarse=exhaustive
# Experimental screening: run coarse peers before fines.
python -m pytest --leela --target src --leela-coarse=screen
```

The Python API is `Engine(coarse_mode="off" | "exhaustive" | "screen")`.
Selecting a coarse mode explicitly adds both structural probes independently of
configured fine operator categories. The existing narrower `assignment` category
is unchanged when coarse mode is off. When a general assignment probe is actually
selected, its equivalent legacy name-assignment probe is deduplicated.

Each initialized `Assign` or `AnnAssign` can replace its entire RHS with `None`.
This includes simple names, annotations, chains, tuple/list/starred destructuring,
attributes and subscripts. Targets and annotations remain intact, RHS effects are
not evaluated, and Python's usual target evaluation/unpacking still occurs.
For example, `box[index()] = initialize()` becomes `box[index()] = None`:
`initialize()` is not called, but `index()` still is. Chained targets retain
left-to-right target evaluation. Statement removal instead suppresses both
initializer and target effects. Public synthetic runtime tests check subscript,
attribute and chained targets, not only the resulting AST shape.
Destructuring `None` usually raises `TypeError`; that is a meaningful runtime
mutation, not a syntax-invalid candidate. Literal-None initializers,
annotation-only declarations, augmented assignments and assignment expressions
have no RHS probe. Augmented assignments can still have a removal probe.

Statement removal replaces a selected **AST leaf statement with `pass`**. This
removes its execution without deleting neighboring semicolon statements or
breaking an otherwise-empty suite. Supported statements are assignments,
augmented assignments, nonliteral expressions/calls/await/yield, returns, raises,
assertions, deletes, breaks and continues, including inside nested
if/else/for/while/try/except/finally/with suites. `pass` retains the statement's
source location. It is not literal line deletion.

Conservative exclusions: compound statement headers/whole compound blocks,
function/class definitions, imports (including future imports), scope
declarations, `pass`, literal expressions/docstrings and annotation-only
statements are not removal candidates. These exclusions avoid broad signature,
import and scope changes in this initial implementation. Tests cover unsupported
forms explicitly. A line-1 `# leela: skip` protects the whole file; a skip comment
anywhere in a leaf statement protects that complete coarse statement.

## Scheduling and accounting

The two probes are **peers**, not a deletion > None implication chain. Finish all
applicable coarse peers for diagnostics. A surviving peer holds the gate and
leaves contained finer mutants **deferred/untested**. A kill from the other peer
must not reopen that gate: regression tests cover both survivor/kill orders.
All confirmed-killed peers
permit fines to execute normally; they do not supply fine verdicts. Errors and
timeouts also hold a gate rather than masquerading as confirmed program kills.
Statements without an applicable probe run ungated.

Grouping uses full AST spans and UTF-8 byte columns, not just physical lines:
semicolon siblings remain independent, multiline RHS expressions share their
assignment's gate, and an outer predicate is not gated by a nested leaf's probe.
This is deliberately more conservative than suppressing every mutation on a
physical line. Existing coverage selection is used, with the union of coverage
on the complete coarse statement span and the usual session fallback. Existing
diff selection remains start-line based: a header-only change can select a
coarse statement; an RHS-only change can run fines ungated. It does not silently
discard the legacy RHS probe when only its RHS is selected by a diff.

All probe decisions are **run-local**. No mutation verdicts or deferral decisions
are persisted. Every invocation reruns probes against the current source, tests,
selection and dependencies. Fixing tests/code therefore resumes fines as soon as
all peers are killed. A cold CLI regression keeps the selected test and target
unchanged, strengthens an assertion in the test's imported dependency, and checks
that surviving probes are rerun and formerly deferred arithmetic mutants produce
real killing events. This also verifies that deferred mutants produce no JSONL
verdicts in the weak run. Ordering hints, if enabled, remain hints, not verdicts.
Coarse modes reject sharding/plan generation: splitting peers from their fine
statements would invalidate the gate. The fresh-execution/runner protocol is not
changed.

`RunResult.deferred` contains `Mutant` objects, **not `MutantResult` objects**.
`mutants_tested`, kill/survivor counts and scoring include only actual outcomes.
`complete` is false when work was deferred or execution stopped before all
eligible work was accounted for. The existing numeric score remains an observed
score, not an exhaustive score. Terminal and HTML explicitly label deferred runs
INCOMPLETE and warn that the score covers observed outcomes only. JSON lists
deferred identities, reason, count and completeness separately. JSONL remains a
stream of actually executed runner calls; deferred entries produce no fabricated
timing/verdict events. Use the terminal/JSON summary for incompleteness, not JSONL
absence as proof of a kill. The CLI fails for survivors **or deferred work**,
including when `fail_on_error=false`; screening cannot turn an unresolved gate
into a passing full run. There is no threshold/default/CI-gate change.

## Reproduction and measurement

From an environment with the package and pytest-describe installed:

```sh
python examples/coarse_screening/benchmark.py --output /tmp/coarse-results.json
python -m pytest tests/leela/describe_coarse_screening.py tests/leela/describe_coarse_integration.py
```

The benchmark starts a fresh process for each case/mode and uses real baseline,
AST application, runner and pytest execution. It compares ordinary mode, exhaustive
with probes, and screening. It intentionally uses `Engine`'s existing all-category
default, not the CLI's narrower default categories. The old name-assignment RHS
probe is counted as a fine in `off`; coarse modes replace it with a general probe.
The generated tests use `describe_*` / `it_*` and retain the same assertions in
every mode. `examples/coarse_screening/sample.json` records one Python 3.12.16 run
in a disposable locked development environment:

| Target | Mode | Coarse calls | Fine calls | Deferred | Killed / survived | Wall seconds |
|---|---|---:|---:|---:|---:|---:|
| Well covered | off | 0 | 8 | 0 | 8 / 0 | 8.031 |
| Well covered | exhaustive | 3 | 7 | 0 | 10 / 0 | 7.889 |
| Well covered | screen | 3 | 7 | 0 | 10 / 0 | 4.892 |
| Poorly covered | off | 0 | 8 | 0 | 4 / 4 | 5.043 |
| Poorly covered | exhaustive | 3 | 7 | 0 | 6 / 4 | 7.230 |
| Poorly covered | screen | 3 | 2 | 5 | 4 / 1 | 2.956 |
| Counterexample | off | 0 | 4 | 0 | 2 / 2 | 2.764 |
| Counterexample | exhaustive | 3 | 3 | 0 | 3 / 3 | 3.373 |
| Counterexample | screen | 3 | 1 | 2 | 2 / 2 | 3.780 |

All rows had zero runner errors. Well-covered code pays for two additional
executions compared with ordinary mode (one old assignment probe is replaced,
three structural probes are added). Screening and probe-exhaustive mode execute
identical work there. Poor coverage saves five fine executions relative to the
probe-exhaustive reference, but loses the observation of **two real fine kills**.
The counterexample saves two executions but was slower in this wall-time sample.
These single samples on a shared worker are noisy, not statistical evidence of a
production speedup; even identical-work rows vary substantially. Probe overhead
is real in execution counts, and cannot be inferred away from those timings.

The explicit counterexample is `x = 1 * 0; return 42` in a function whose test
asserts only the returned 42. Both assignment probes survive. The supported typed
`Mult -> FloorDiv` mutation raises `ZeroDivisionError` and is killed in exhaustive
mode, while screening correctly leaves it untested. Consequently **coarse
survival does not imply fine survival**, even on these tiny synthetic examples.

Recommendation: keep screening explicitly opt-in as an early diagnostic workflow;
use exhaustive mode for complete mutation evidence and established gates. Before
any default change, measure repeated/randomized trials on representative real
projects, including lost fine kills, probe overhead and coverage-selection cost.
The benchmark is synthetic, not a production performance claim.

## Hierarchy limits

The existing registry families remain arithmetic, comparison, boolean, unary,
return, bitwise, dict_value, assignment, augmented_assign, ternary, decorator,
control_flow and exception (see `operators.py` for the actual typed/untyped
replacement lists). This implementation adds only the two explicit structural
probes. It does not promote existing return mutations into probes or invent a
severity ladder across these families. Program-specific masking, exceptions,
side effects and overloaded operations prevent a generic sound hierarchy.
Possible future context-bound ordering DAGs or measured test kill-set relations
must remain distinct from proven subsumption and from the observed/deferred
accounting implemented here. No persistent inference/cache or equivalence claim
is introduced.
