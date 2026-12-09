# Pith cd06f3be: staged-evidence continuation

Diagnostic branch `work/cd06f3be-matched-with-evidence`, parent
`e98ce4b61bf2754c666c08edcdd29998c0fc3008`. No production source, workflow,
required gate, scoring, main, #94, or #98 changes. No push, Actions dispatch,
repeat selector preflight, or full-project mutant replay was performed.

## Verified inputs (not HOME)

Inputs are staged at `/work/.git/timeout-evidence`. CRC checks pass for both ZIPs;
Git verifies the complete-history bundle. SHA-256, also pinned in
`scripts/matched_replay_evidence.py`:

| File | SHA-256 |
| --- | --- |
| `original-48125216990.zip` | `40daa765f9b80cd033a3038d645c06a73f9fd3bec253c8ca77c1679c283d7bf2` |
| `selectors-48190214004.zip` | `c28a25df65b9c006a1519b66dc040d9beb58b02d4b168d5563d3c97de9b0a3bb` |
| `replay-worker.bundle` | `60f1e6db88576fb7b259db08164779e06be100f1954113c01609e5ba518ae303` |

Bundle refs, exactly:

- `work/d4561c51-describe-capture`: `e3f229ed746d04578c0a3f1004f407752215ce51`
- `work/d4561c51-describe-convention`: `80590d6246b9086601e96498747b3867848bb15e`
- `work/d4561c51-describe-replay`: `0b963d4f91348eed949b4190dc08b008b6dec9c1`

The preserved wrapper is restored from `0b963d4`, including ancestor
`18abbff96a9f03193638c197a808c266b86627bf` and its describe-style tests.
It is not a new implementation of historical identity matching. The small
continuation relocates downloaded plan/event/stack paths, retains independent
baseline progress, and aligns the outer observer with the outer process budget.
The 950-second outer budget is **not** a per-mutant deadline change.

## What the ZIPs establish

Original source/receipt commit is
`5fcf022c1b6d6c01bf09ef5a0a4787b7acf67c6e`. Original plan:
`91f420b91ee76e590affd9a911d35e135a5d8841919cb563c7f55055d3105079`.
The audit verifies all 1,302 serial event identities/order and all four
651-event planned lanes against their real completion receipts and hashes.
Execution receipts bind commit, plan, run/attempt and JSONL hashes. The two
hosted workers have distinct boot/runner identities and overlap. Recomputed
verdict disagreements equal the original comparison. The original ZIP has
**no serial completion receipt**; none is invented. Current proof code expects
newer sidecars, so it must not be used to manufacture missing old receipts.

Fresh plan: `647047ef4e75d54330c646e5535e6c370aea591d9cdac15891374a09813e6edc`.
Run **48190214004**, attempt 1, Python **3.13.18**, commit **e98ce4b**:
**1,326 occurrences, 1,723 tests**, equal full ordered selector/identity/test-order
lists in planner, verification-only serial, planned 0/2 and planned 1/2.
All four lanes exit 0 within 950 seconds; snapshots/plan/logs/stacks match their
receipt hashes; installed versions/host/boot/run context match. Boot ID:
`b65a0d92-494d-457c-a930-4fac3ba87c75`. Outer event files are empty and completion
receipts absent. This is a successful selector-only gate, **not mutation parity**.

## Four exact identities, not numeric cross-plan matching

All paths below are under `src/pytest_leela/`, with corresponding
`pytest_leela.*` modules. IDs are reported only after unique six-field matching.
The runner's historical line **1133:7** and current **1240:7** have one exact
literal/AST predicate each and the same pinned Git blame origin
`19e690a9b04104a4236b6a5d232d5c2d85ad0fd6`, original line 886.
Neither original row nor sealed plan is amended.

| Historical identity | Current identity | Old → fresh ID | Original serial / sequential / hosted |
| --- | --- | --- | --- |
| `models.py:33:37 Add → Mult` | unchanged | 423 → 424 | killed / timeout / timeout |
| `runner.py:1133:7 And → Or` | `runner.py:1240:7 And → Or` | 980 → 996 | killed / timeout / timeout |
| `engine.py:208:8 condition → negate_condition` | unchanged | 131 → 131 | killed / killed / timeout |
| `html_report.py:203:19 And → Or` | unchanged | 257 → 258 | killed / timeout / killed |

These are **original** verdicts, not new replay results. The controls isolate
hosted-only and sequential-only historical disagreements. Their old assigned
partitions differ from fresh membership: do not force old IDs/partition membership
onto the new plan. In the fresh plan, 424/996/258 belong to 0/2, 131 to 1/2.

Preparation retains exact full selector arrays, source/module identities,
original lane execution context and **every predecessor occurrence in lane order**
in `.git/timeout-evidence/matched-preparation.json` (not committed). It also
records fresh calculated deadlines from effective timing maps, without changing
any map or deadline. Illustrative seconds, rounded here only:

| Historical label | Selector count | Serial preflight deadline | Planned sealed deadline |
| --- | ---: | ---: | ---: |
| #423 | 52 | 47.783583 | 45.762762 |
| #980 | 23 | 50.148924 | 51.601493 |
| #131 control | 52 | 46.868382 | 44.845741 |
| #257 control | 60 | 57.068887 | 59.423064 |

These are **not actual replay attempts or historical deadlines**. Serial replay
uses its own live inputs under the preserved protocol; its preflight value is
not a frozen replay deadline. Serial and sealed deadlines already differ:
asserting matched deadlines across those lanes would be false.

## Last actual test/phase

All four gate observers last report this exact test:

```text
tests/test_targeted_host_probe.py::describe_targeted_host_probe::it_verifies_real_selectors_without_dispatching_mutants
```

Stage **baseline**, phase **teardown**, outcome **passed**, at 484.059702,
485.906644, 510.536748 and 541.777707 seconds for planner, serial, planned-0,
planned-1 respectively. Each records baseline-end and observer-stop. These are
actual test reports, not a sampled stack's inferred last test. For original
#423/#980/control attempts, **last actual test and timeout phase are unknown**:
no original runner-attempt sidecars are in the ZIP. A verdict's wall time cannot
supply them. New fixture attempts retain selected/collected test IDs, last node,
phase, watchdog/deadline snapshot, control/confirmation ordinal and crash/exit.
An outer process kill is not an invented runner timeout verdict.

## Blocked: matched fresh-process versus original-predecessor replay

The staged original ZIP contains the sealed plan, verdict events, execution
receipts and logs, but **not** per-mutant ordered selectors, collected test order,
runner attempts, or original serial live timing inputs. The bundle preserves
source history, not an original predecessor process checkpoint. Fresh gate
selector equality is within the fresh plan, not between historical and fresh
plans. Adding only four targets also discards non-target predecessor state.

Consequently this continuation prepares the exact identities, fresh selector/
deadline requests and historical predecessor sequences, but **does not execute
or claim a matched predecessor comparison**. No new historical verdicts or causal
attribution are available. The restored `ReplayDispatch` runs only the four
matched occurrences in lane order and deliberately refuses full-shard completion;
it is an **isolated bounded replay**, not an original-predecessor replay adapter.
Do not relabel it or use its events as full-shard completion/scoring evidence.

Before one authorized hosted matched trial:

1. Recover original attempt/selector evidence, or reconstruct selectors in the
   exact original public-source/environment checkout and have the unchanged
   real `Shard.resolve` accept the original fingerprint. Never substitute fresh
   selector arrays for historical ones. Report failure/unavailability explicitly.
2. Compare exact ordered selectors/test order and actual per-attempt deadlines
   by six-field identities before interpreting verdict differences. Preserve
   original sealed times for planned lanes. Missing original serial live inputs
   remain a limit on exact deadline parity; wall time is not a deadline.
3. Prepare full assigned predecessor sequences from the original lane order in
   the manifest, not just the four matched targets. Do not alter source, sealed
   plans, membership, completion receipts or event IDs to make them fit. Any
   bounded-prefix adapter must remain external and explicitly non-completion.
4. Use new hosted processes with Python 3.13.18 and the locked versions. Retain
   independent progress/stacks plus attempt traces through cutoff. Record old
   and new commit, host/boot, environment, ordered selectors and timing sources.
   A new host cannot reproduce the old host/process state by declaration.

### Exact offline handoff (safe to repeat with a new output name)

From this delivered diagnostic commit, import the supplied bundle once if needed:

```sh
git bundle verify /work/.git/timeout-evidence/replay-worker.bundle
git fetch /work/.git/timeout-evidence/replay-worker.bundle \
  'refs/heads/*:refs/remotes/evidence/*'
python -m scripts.matched_replay_evidence \
  --evidence /work/.git/timeout-evidence \
  --output /work/.git/timeout-evidence/matched-preparation-next.json
```

This command validates pinned ZIP/bundle hashes, all receipts/selectors and Git
mapping and writes an exclusive preparation report. It dispatches nothing.
Current retained preparation SHA-256:
`55f6d8c9b395ecab649264d4d26aa301708b5870cf3c4a1cb9f4be8840243e79`.
Raw artifacts and the large predecessor/selector manifest stay uncommitted.

**Do not replay against the restored harness checkout.** `Shard.resolve`
fingerprints every project `.py` file, including scripts/tests. Make an untouched
worktree at exact `e98ce4b61bf2754c666c08edcdd29998c0fc3008` outside the harness,
with the harness on external `PYTHONPATH` and pinned worktree `src` taking
precedence. Keep environment/evidence external as well. A predecessor experiment
needs its separate original-source worktree. No duplicate gate is required or
authorized by this handoff. No hosted execution command is presented as ready
while the matched predecessor/deadline blockers remain.

## Local verification, not hosted execution

CPython **3.13.13**, uv **0.11.19**, locked dev/Django dependencies:

```sh
python -m pytest -q tests/test_matched_replay_evidence.py \
  tests/test_four_target_replay.py tests/test_targeted_host_probe.py \
  tests/test_hosted_shard_proof.py tests/test_baseline_observer.py \
  --basetemp=/tmp/cd06-matched-final
```

**49 passed in 65.85s**. New tests are describe-style. They exercise gate hash/
context/selector rejection, empty events/no completion enforcement, archive path
rejection, actual last phase, and argv relocation without test/target changes.
Preserved real small fixtures exercise kills, loop timeouts, selector drift,
live/sealed timing routing and refusal of full-shard completion.

An earlier local fixture run under `.git/cd06-tools/fixtures` failed (3 failures,
6 errors): pytest inherited `/work/pyproject.toml` instead of fixture configuration.
The corrected run uses `/tmp` fixtures, outside the checkout, and passes. This
was fixture placement, not hosted evidence or a production fix. Logs and copied
fixture evidence are retained under `.git/cd06-tools/`. No full-suite pass claimed.
