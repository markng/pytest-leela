# Pith cd06f3be: branch-only selector preflight

Standalone branch: `work/cd06f3be-targeted-host-trace`, based directly on public
#98 head `6e809808edbbdc9b2b4680bfc30abc8390c5c5af`. Keep #98 unmerged.
Do not merge this diagnostic into #94, #98, or main, or open a second production
PR. No required check, release workflow, public schema, or production source
is changed.

## Bo: normal GitHub push path

From the delivered commit/branch in an ordinary authenticated checkout:

```bash
git switch work/cd06f3be-targeted-host-trace
git merge-base --is-ancestor 6e809808edbbdc9b2b4680bfc30abc8390c5c5af HEAD
git diff 6e809808edbbdc9b2b4680bfc30abc8390c5c5af -- src .github/workflows/hosted-shard-proof.yml .github/workflows/python-package.yml
# The preceding diff must be empty.
git push -u origin HEAD:work/cd06f3be-targeted-host-trace
```

The push starts **one** `Targeted host selector preflight` Linux Actions job;
no draft PR or workflow_dispatch is needed. The old full proof only triggers
on its separate `work/cd06f3be-hosted-shards` branch and is not requested here.
The job is capped at 35 minutes, each pytest lane at 950 seconds (explicit diagnostic `--timeout 950`), and runs all
four lanes sequentially on the **same VM and locked environment**. Inspect the
job, then download `targeted-selector-preflight` (7-day retention). Do not commit
the artifact or raw logs. No legacy credentials are needed or used.

Python is pinned to **3.13.18**, the existing benchmark host version, not floating
3.13. `uv==0.11.19 sync --locked --extra dev --extra django` installs into an
external environment. Every lane records the complete installed version list,
Python build, platform, commit, boot ID, runner, Actions run/attempt, argv,
return code, elapsed time, and snapshot SHA-256. These are diagnostic integrity
records, not signed attestations or mutation completion receipts.

## What the actual instrumentation proves

`scripts/targeted_host_probe.py` is an explicitly loaded pytest plugin. It binds
only the configured lane's `Shard.resolve` instance, leaving test-created Shards
alone. The real ordinary tests, coverage collection, ordered `Engine._tests_for`
selectors, and full clean baseline run first. The wrapper invokes the unchanged
real resolver, so its full source/dependency/test-order/selector fingerprint
checks must pass. It then writes the real inputs and returned timing map and
raises the already-supported `SelectionTraceWritten`, before mutant dispatch.

The lanes are planner, ordinary **verification-only serial** (`--leela-verify-plan`,
not shard 0/1), and planned 0/2 and 1/2. All reconstruct the **complete** self-check
target set. Serial retains live timing inputs; planned lanes return sealed timing
inputs. Snapshots contain every exact path/module/line/column/operator/replacement
occurrence and every ordered selector list, plus full collected test order.
`comparison.json` requires equality of those lists, plan seal, fingerprint and
identities. Failures retain raw lane logs and any rejection snapshot; absence of
a successful comparison is not equality. Event files must be empty and completion
receipts absent. `executed: false` is never a mutant verdict. Ordinary tests may
internally execute small mutation fixtures, just as in the existing test suite;
the outer self-check dispatches **zero** mutants.

This is fresh selector-only evidence for this commit/host, not independent-host,
full-run, optimized-order, historical, deadline, verdict, or causal parity.

## Why no targeted verdicts yet

The original verified comparison receipts/identity rows for #423, #980,
hosted-only #131 and sequential-only #257 are not present in this checkout.
Numeric IDs are **not** accepted as historical identities. Before replay, obtain
the exact original path + line + column + operator + replacement from those
receipts privately, and resolve each uniquely against a fresh plan. Never put old
logs or credentials in Git, and never replace the original verified receipts.

The existing serial-verification/shard protocol verifies the full occurrence
list/fingerprint and requires all assigned events for completion. There is no
supported execute-one switch. Editing a sealed plan or simulating events would
not be faithful; directly calling the runner or filtering the engine loop loses
full-run predecessor state and is at best **isolated replay**, not causal parity.
This probe deliberately does neither. After hosted selector proof, an isolated
execution probe would need an explicit opt-in dispatch seam, exact identity
resolution, original receipts, and its own clearly non-completion evidence.
Selector equality alone cannot explain the historical kill/timeout divergence.

## Local verification and reusable commands

Use an environment **outside** the checkout (also keep evidence outside it):

```bash
python3.13 -m pip install uv==0.11.19
UV_PROJECT_ENVIRONMENT=/tmp/leela-probe-env uv sync --locked --extra dev --extra django --python python3.13
/tmp/leela-probe-env/bin/python -m pytest -q tests/test_targeted_host_probe.py tests/test_hosted_shard_proof.py
# Optional local self-check selector preflight, not hosted evidence:
/tmp/leela-probe-env/bin/python scripts/targeted_host_probe.py --evidence /tmp/fresh-selector-proof --timeout 950
```

Verified locally with CPython **3.13.18**: **7 tests passed**. Locked versions
include pytest 9.0.3, Django 6.1.2, pytest-django 4.14.0, pytest-describe 3.1.0,
and pytest-leela 0.25.2. The small real fixture covers all four lanes with mutant
dispatch forbidden, live/sealed timing routing, empty event/no completion output,
exclusive evidence creation, and reversed ordered selectors rejected by the real
serial fingerprint check before dispatch. Existing proof tests also remain green.
A separate attempt at the ordinary full test suite exceeded the local command
time budget; no full-suite pass is claimed. No hosted Actions run is claimed by
local tests: Bo's push above is the next hosted action, and only its artifacts can
supply the requested actual hosted traces.

## Budget correction from run 48186556943; Bo handoff

Continuation starts at exact diagnostic head
`471d792710354702449c92a4eefd3a249d76ebe4`. Supplied hosted observation:
11 independently sampled stacks; outer baseline starts at **300.377s**;
**different tests** return call results through **479.27s**; outer selector
probe expires at **480s**, with no plan/snapshot and no outer mutant dispatch.
Raw hosted artifacts were not supplied here, so these are reported observations,
not newly verified hashes. This is baseline progress at cutoff, not evidence
of a single stuck test or mutant timeout. Only 179.623s remained for the second
full pass. It does not explain the original #94/#98 verdict differences.

The CLI now accepts finite positive `--timeout SECONDS` (default 480 for
compatibility), covering initial tests + clean baseline + real resolver per
lane. It sets both parent timeout and independent observer duration. Execution
receipts record `timeout_seconds` and argv. No per-mutant deadline changes.
The branch-only workflow now explicitly invokes:

```sh
python scripts/targeted_host_probe.py --evidence "$RUNNER_TEMP/selector-proof" --require-hosted --timeout 950
```

The job limit remains **35 minutes**. Four sequential 950s lane ceilings are
not reserved time and could exceed that aggregate cap. A complete hosted gate
within that cap is not guaranteed. If the single authorized run fails, retain
partial evidence; do not dispatch replay, launch duplicate long runs, relax the
job cap, filter tests or substitute baseline timing to manufacture a green gate.

### Local proof, not hosted full-project evidence

CPython **3.13.13**, uv **0.11.19**, locked dev/Django environment:

```sh
python -m pytest -q tests/test_baseline_observer.py tests/test_targeted_host_probe.py tests/test_hosted_shard_proof.py --basetemp=/tmp/cd06-fixtures
```

**20 passed in 43.17s.** New tests use pytest-describe; CLI forwarding of 950
and rejection of zero, negative and nonfinite budgets are tested. The real
small four-lane fixture runs with 950, verifies matching parent/observer budget,
plan/snapshot hashes, ordered selectors, initial/baseline progress, and a
mutant-dispatch function that raises if called. The orchestrator checks empty
outer event files and absent completion receipts. Independent sampler and
five-second timeout tests remain green; sampler source is unchanged.
This tests plumbing, not that 950s suffices on the hosted full project.

Local retained evidence:
`.git/cd06-tools/fixtures/it_verifies_real_selectors_wit0/evidence/`,
manifest `.git/cd06-tools/proof.json` (not published artifacts).
Exact local receipt: **7 occurrences**, **2 tests**, `executed: false`,
`ordered_selectors_equal: true`, plan seal
`db2f78e11099e5fe9ba6ce106d6a3f24ab4c8721cad220c04d0cbe588c4d0eb0`.
SHA-256:

- plan: `e83d3e7fed83c830784651bf6ef48b910f0303faddb28a60cd1974054ae46f28`
- comparison: `b7fd5b16c79e358d9c31a6c4215d6f4776c2a79e817e43543be94a76969c9c68`
- planner snapshot: `928f27444f2f5dfb368d87ec043a4e588aed02646e48fd5d8087615e421b7ba7`
- serial snapshot: `481b5ed53a8ce48fe18f58a38988484a1bede0d664ce3042bc1f1ddb15c36f2b`
- partition 0 snapshot: `9307af75e0573e5cf33b4fd6b81a6777202786e8bedd7ca739c9d8d8667b0782`
- partition 1 snapshot: `988a73820b7093c5a3dfb69993a91557afaa6ba21c9e5d285e7455d615046845`

### Publish once; require real hosted evidence before replay

Normal Git `push --dry-run` failed here: `could not read Username for
'https://github.com'`. No branch was published or Actions run started.
Bo should publish the delivered exact commit/tree to
`work/cd06f3be-targeted-host-trace` using the normal authenticated path above,
without touching #94/#98/main. This checkout's working branch has a different
name: publishing it under that name will not trigger the diagnostic workflow.

Before replay require hosted `comparison.json`, all four successful execution
receipts with matching commit/boot ID/run and 950s budgets, hashes matching the
real plan and all snapshots, equal ordered selector/identity lists, empty outer
mutant events and absent completion receipts. Preserve stacks and progress
independently; do not overwrite original evidence.

The preserved four-target replay and historical identity map are **not present
in this supplied checkout**. Obtain them from their custodian rather than
reconstructing identities from numeric IDs or implementing a replacement replay.
Only after the real hosted gate succeeds, resolve each original exact identity
uniquely and use that preserved replay to compare serial and both hosted
partitions with identical ordered selectors and per-target deadlines. Record
for each identity the three verdicts, exact selectors/deadline, elapsed time,
timeout phase and receipt references; list exactly which lanes disagree.
Keep isolated replay distinct from historical full-run predecessor state.
Until those artifacts exist, exact historical disagreement and cause remain
**unverified**; this change supplies no new mutant verdicts.

## Staged-evidence continuation

The prior missing-evidence handoff is superseded by
[four-target-replay.md](four-target-replay.md). The staged original ZIP, successful
hosted gate **48190214004**, and exact replay bundle are now verified. Do **not**
repeat the selector preflight or use the old push instructions to trigger another
run. Restored external harness preparation is available, but matched historical
predecessor/deadline parity remains blocked; no new mutant verdict is claimed.
