# Deadline-input diagnosis and bounded handoff

Ticket cd06f3be-887c-4221-87ea-1baf8436217a. Branch-only base
`2accb3c334a0b42a3b323d895037bcf58074e7ed`. No library changes, main changes,
PR94/98 merges, package publication, scoring changes or required-gate edits.

## What the hosted evidence establishes

Run **48228133050**, artifact **16250143999**: four equal **ordered selector**
comparisons, three serial kills/planned timeouts and one kill/kill (996), no outer
timeouts, empty attempts sidecars. These observations and sums are ticket-supplied.
The public artifact metadata was independently fetched: head is the exact base,
SHA-256 `9a8a5709f4335f36a69243fa07b9128edfeb77f630d32284138361d73d928e3c`.
Archive download in this guest returned HTTP 401; its contents were **not**
redownloaded or independently reverified here. Do not equate metadata with ZIP
verification. The staged selector ZIP was hash/CRC/receipt/plan verified locally.

## Exact input and formula (untouched e98ce4b library)

* `plugin.py:345-348`: `pre_coverage_map.test_times` aliases the outer
  `CoveragePlugin.test_times` dictionary.
* `coverage_tracker.py:66-75`: monotonic duration from the setup hook to the
  teardown hook, with line tracing active. This is **not** a fresh clean-baseline
  measurement or whole-session wall time; it does not include collection and
  the complete teardown/cleanup cost. Re-entrant pytest/subprocess tests can
  have substantial environment/process-history-dependent costs.
* `engine.py:217,230-236,274-285`: take that timing dictionary, run the clean
  baseline, resolve the shard, pass the resolver's result as `test_times` to
  every mutant. The clean baseline does **not** recalibrate the timer.
* `shard.py:245-253,275`: the writer seals its measured times; verification-only
  **serial returns live `times`, planned returns `plan.times`**. The fingerprint
  binds full source/environment/ordered selectors, not equality of observed
  runtime measurements. The seal authenticates the historical timing map;
  it does not establish that it predicts a later run's duration.
* `runner.py:877-884`: if both timing map and nonempty selectors exist,
  `S = sum(test_times.get(node, 1.0) for node in test_ids)` and
  `D = max(2*S + 1.0, 5.0)`. Missing nodes contribute **1s each**. The timer
  starts before inner pytest collection. On expiry it sets the timeout event;
  the protocol plugin checks it at test boundaries.
* `runner.py:324-367`: when POSIX/main-thread/caller-alarm conditions allow,
  a separate SIGALRM backs this up at **D + 1s**, raising SystemExit. Off-main,
  unsupported platforms or a caller-owned alarm leave cooperative-only timing.
  The observer installs no timer or signal handler of its own.
* `InnerSession.run`: eviction precedes the timed inner pytest call; further
  eviction/restoration follows it. Whole runner elapsed time includes cleanup;
  do not interpret a late completion record as a late deadline firing.

Using the supplied rounded sums (seconds):

| Fresh ID | Serial D | Planned sealed D | D using planned lane's live sum |
| --- | ---: | ---: | ---: |
| 424 | 67.6136 | 45.7628 | 60.3248 |
| 131 | 66.3328 | 44.8458 | 70.8658 |
| 258 | 78.1852 | 59.4230 | 71.6938 |
| 996 | 67.6810 | 51.6014 | 62.0766 |

Thus divergent budgets are explained by a deliberate **different timing-map
route**, not selector inequality. Planned live sums exceed sealed sums by
32.5%, 59.3%, 21.0%, 20.7%. This makes timing staleness a concrete candidate,
not proof that changing the budget would fix the three timeouts. Neither these
aggregates nor periodic frames establish which nested test, wait, subprocess
or cleanup caused the hosted timeout. A per-test causal explanation of those
historical slowdowns remains **unproven**.

## Missing evidence: reproduction and branch-only repair

Full target eviction can remove `pytest_leela.runner_evidence`, even though
ordinary project-module eviction excludes Leela internals. Its post-cleanup
import then owns new ContextVars, not the outer writer/scope. A deterministic
negative regression evicts that module during the second eviction of a real
`InnerSession.run`: the library sidecar is empty. Against the base observer the
new pytest-describe test fails with `records == []`; with the repair it retains
identity 131, attempt 1, exact selectors, 7.5s deadline, phase/node and stack.
This reproduces a sufficient mechanism for missing evidence; the inaccessible
hosted ZIP cannot prove every historical empty write had that cause.

The diagnostic retains the original evidence module object and independently
scopes actual engine mutant calls. Each actual initial/control/confirmation
attempt is serialized to a private buffer **after** execution, then flushed as
`runner-attempt` in the observer log. It uses the library attempt schema plus
`deadline_input` (selected timing values, sum, fallback nodes, exact formula).
The ordinary attempts/public result JSONL formats are unchanged; no duplicate
attempt is injected into the ordinary sidecar. Summaries retain both sources
separately as `attempts` and `observer_attempts`.

The actual session enables the library's existing metadata phase/stack hooks.
Nested test sessions remain excluded and see a cleared writer, without entering
an event sink. The existing negative sink-membership regression still passes.
Watchdog callbacks flush **runner-deadline** immediately at timer firing/alarm
interrupt, including identity, attempt, phase, last node, original stack,
monotonic event time, observed arm time and exact timeout duration. The computed
absolute cooperative deadline is explicitly **nominal** (the arm notification
precedes Timer.start), not an invented precise OS scheduling timestamp. The
separate hard interrupt duration is recorded when an alarm was armed.

A real blocked-test subprocess confirms this path without any inherited writer:
5s timer, 6s hard interrupt, phase `call`, last node
`test_subject.py::test_wait`, top frame `test_wait` line 3 (`time.sleep`). Its
complete deadline/attempt records are retained. This is a **fixture timeout**,
not a reproduction of the three hosted timeouts.

## Bounded actual-source experiment, not another matrix

`scripts/same_selector_timing.py` verifies the staged selector archive, untouched
pinned source and explicit mutation identity. It runs only **131**, two fresh
processes, one selected unmutated coverage control and one mutant per process.
The 52 ordered selectors are taken unchanged from the verified gate; one cell
uses sealed timings, the other a snapshot of its own selected-control timings.
It neither rewrites a plan nor claims Shard verification/completion authority.
No optimize-order hints, deadline multipliers, timer floors or original plan
memberships are changed. Each child retains the **950s** outer process-group
limit; missing/drifting attempt evidence fails the diagnostic. Controls may
trigger the target tests' ordinary nested work; no full 1723-test outer suite
or four-mutant matrix is run.

Local Python **3.13.18**, pytest **9.0.3**, locked dev+django dependencies:

| Cell | Effective sum | Deadline D | Complete attempt elapsed | Verdict |
| --- | ---: | ---: | ---: | --- |
| sealed | 21.922870641 | 44.845741282 | 18.082051098 | killed |
| live | 21.600142262 | 44.200284524 | 18.107724359 | killed |

Both attempt collection orders equal all 52 requested IDs. Both fail at test 25,
`tests/leela/describe_engine.py::describe_Engine_run::it_populates_coverage_map_in_run_result`.
Sealed cell's measured control sum was 21.902634665. Both cells finish around
41s with zero outer/inner timeouts. **No hosted timeout reproduced.** Fresh local
selected-control times being close to sealed times refutes a universal claim
that the sealed values are always too small. It does not explain the hosted
full-session slowdown or establish predecessor parity.

Retained failed harness iterations: v1 checked a baseline collector field that
is populated only with evidence enabled, and rewrote an exclusive receipt path;
v2 accidentally re-injected its coverage plugin into the mutant and retained a
mutable timing alias (post-run sums no longer equaled actual deadline inputs).
v3 restores pytest.main after the control and snapshots timings before mutant
execution. Only v3 is evidence for the table. These failed iterations and their
logs are retained, not silently counted as valid comparisons.

## Validation and publication

* Red negative: **1 failed, 11 deselected** against base observer (empty records).
* Final five focused diagnostic files: **50 passed in 34.20s**; subsequent final
  observer/summary/experiment tests: **21 passed in 12.30s**.
* Runner/evidence unit files: **237 passed in 25.83s**.
* `uv lock --check`, mypy (22 library files), `git diff --check`: passed.
* Real timeout evidence separately retained after final observer changes.

Required Python package and publishing workflows remain untouched. Only the
existing **branch-only** fresh-diagnosis workflow now runs this two-cell probe
instead of another full three-lane/four-mutant replay. Its Python pin, uv pin,
55-minute job budget, 950-second child budgets, read-only permissions and
always-upload `fresh-four-diagnosis` artifact contract remain intact. Inspect
**timing.json**, not diagnosis.json, for this new focused artifact.

The full replay driver remains available with the repaired observer, but should
not be rerun automatically: first inspect the two-cell hosted evidence. If it
also kills both, retain that negative result; a later explicitly authorized
single-lane history-sensitive replay may be needed. Do not label this fresh
selected experiment as a Shard receipt or historical parity.

Normal authenticated branch publication only, no credentials/settings changes:

```sh
git push origin refs/heads/work/cd06f3be-hosted-fresh-replay
# Only if guest push fails, transfer the verified bundle to the operator clone:
git bundle verify /path/to/cd06f3be-deadline.bundle
git fetch /path/to/cd06f3be-deadline.bundle \
  refs/heads/work/cd06f3be-hosted-fresh-replay:refs/heads/work/cd06f3be-hosted-fresh-replay
git push origin refs/heads/work/cd06f3be-hosted-fresh-replay
gh run list --repo markng/pytest-leela --workflow fresh-four-diagnosis.yml \
  --branch work/cd06f3be-hosted-fresh-replay --limit 5
# Select NEW run whose headSha equals the verified branch tip, never the old run.
gh run view NEW_RUN --repo markng/pytest-leela --json headSha,status,conclusion,url
gh run watch NEW_RUN --repo markng/pytest-leela --exit-status
gh run download NEW_RUN --repo markng/pytest-leela \
  --name fresh-four-diagnosis --dir fresh-timing-NEW_RUN
```

Record the exact run/head/artifact ID and ZIP hash, both cell receipts, input
seal, selector/collection equality, deadline-input formula checks, attempt
counts, watchdog paths and timeout-time stacks. No outcome is a release gate
waiver or full-shard completion proof.

Retained local evidence: `local-deadline-diagnosis.zip` (CRC checked), SHA-256
`134bdcaa7f6fe6e913a5c536b7809f1dd8457dd0f64012242163531cbd820af5`.
Contains v1/v2 failures, v3 valid cell results/attempts/stacks, formula/collection
receipt audit, red/green test logs, real timeout frames, lock/type-check logs
and public hosted artifact metadata/download refusal. It is local evidence,
not the inaccessible hosted artifact or a replacement for it.

Guest publication was attempted through the existing origin HTTPS URL and
failed with `could not read Username for 'https://github.com': No such device
or address` (exit 128). No credential/config workaround was attempted. Commit
uses the preceding branch's generic Coding Assistant identity via command-local
Git options, not a global identity change. A verified full branch bundle is
preserved at `/work/target/cd06f3be-deadline.bundle`; use the operator actions
above, checking its advertised branch tip against the final handoff SHA before
pushing. No hosted run was dispatched from this guest.
