# Experimental sharding and selection traces

[Documentation index](README.md) · [Project overview](../README.md)

## Plan, execute and verify

See [report schema compatibility](reports.md#shard-compatibility) before consuming
JSONL and receipts.

```bash
pytest --leela-write-plan leela-plan.json --leela-shard-count 2
pytest --leela-plan leela-plan.json --leela-shard 0/2 --leela-jsonl shard-0.jsonl
pytest --leela-plan leela-plan.json --leela-shard 1/2 --leela-jsonl shard-1.jsonl
python -m pytest_leela.shard leela-plan.json shard-0.jsonl shard-1.jsonl
```

Copy the plan from the first command to both workers. Use matching checkouts,
Python, pytest, dependencies, configuration and test arguments. Every worker
runs the ordinary tests, reconstructs the full mutation plan and checks the
full clean baseline before executing its assigned occurrences serially. Workers
reject differences in the checked inputs or selectors and reuse the planner's
timing inputs. Don't divide `--target` between workers.

Run each index once and collect each JSONL file with its `.receipt.json` sidecar.
The verifier checks every assigned `mutant_id`, the plan identity and the exact
event bytes. It returns 0 for complete passing results, 1 for complete results
that fail mutation policy, and 2 for invalid or incomplete evidence. Do not use
worker exit codes alone as proof of completion. Source locations can repeat;
`file_path` is local to each worker.

New completion receipts use schema 2. The receipt and verifier totals report
kills, survivors, timeouts and errors separately. The verifier still accepts
schema-1 receipts and validates their legacy timeout-as-kill totals, then
recovers the separate totals from the shard JSONL. Readers of new receipts
need schema-2 support. Mutation scoring, deadlines, gates and exit behavior
are unchanged.

Use a regular checkout without symlinked project directories and with its Python
environment outside the checkout. The fingerprint includes local `.py` files,
effective Leela config, pytest config, platform and dependency versions. It does
not check all external state (e.g. data files, environment variables, native
libraries or installed package contents); those must be equivalent separately.
Checksums detect accidental changes, not untrusted inputs. This is not a
distributed runner or a speed guarantee. Diff, optimize-order, HTML, benchmark and
xdist modes cannot be combined with sharding.

## Inspect a bounded selection

```bash
pytest --leela-plan leela-plan.json --leela-shard 0/2 \
  --leela-selection-trace selection.json --leela-selection-mutant 0
```

Choose an occurrence ID assigned to that shard in the shared plan. This mode
still runs ordinary tests and the clean baseline, verifies the full local plan,
and writes one fresh sidecar with the selected test IDs, occurrence, plan seal
and fingerprint. It then stops before mutant dispatch. Existing paths, plan
mismatches and unassigned IDs are rejected. Do not combine it with JSONL output
or plan writing. The sidecar's `executed: false` is not a mutation verdict,
completion receipt, or evidence of historical run parity.

## Opt-in hosted proof (not a required gate)

`.github/workflows/hosted-shard-proof.yml` is a separate experiment, triggered
manually or on `work/cd06f3be-hosted-shards`. It does not replace or rename any
`Python package` checks, enable sharding by default, or change publishing.
It uses the current checkout, Python 3.13, the locked dev/Django dependencies
in an external environment, and the existing self-check's **complete target
set and test suite**. Ordering optimization is deliberately absent because the
existing plan protocol rejects it; this experiment is not proof of parity with
the required optimized self-check.

One planner uploads one sealed two-way plan. One reference job runs ordinary
unsharded serial pytest, then both planned shards sequentially. Two matrix jobs
consume the identical artifact, one shard per independently scheduled
`ubuntu-latest` runner. Each shard still uses Leela's unchanged inner serial
pytest execution, coverage selection, clean baseline and timeout rules. There
is no same-guest multiprocessing, CPU pinning, xdist, target splitting or cache
of verdicts. The reference costs additional work; wall-time speedup is not an
acceptance criterion or a promise.

`scripts/hosted_shard_proof.py` verifies existing byte-bound completion receipts
and every planned occurrence, and compares exact per-ID identities/verdicts
across all three modes. Its additional execution receipts record the commit,
plan hash, command, run/attempt/job, runner/boot identity, CPU affinity, Python,
exit code, timestamps and monotonic elapsed time. The hosted verifier rejects
local evidence, shared worker boots/names, missing evidence and zero observed
worker overlap. Overlap uses hosted wall clocks, not a cross-VM monotonic clock;
it includes ordinary tests/baselines, not just mutant dispatch. Inspect raw logs
and Actions job timestamps as well. Checksums are integrity checks, not signed
attestations. Independent hosted VMs do not guarantee identical physical hosts
or freedom from hypervisor contention.

Artifacts retain raw JSONL, Leela receipts, execution receipts, logs, the plan
and `comparison.json` (counts, per-ID disagreements, durations and overlap).
Survivors are valid evidence, not incomplete execution. Timeouts remain a
**distinct verdict**, never parity with a kill, regardless of the existing
receipt score totals. No receipt/schema change is made here (#92 is separate).
A failed/partial job cannot be accepted just because pytest returned 1.
A green result applies only to that commit, environment and run; it is not
historical full timed parity, optimized-order parity, or a release authorization.

## Serial selector binding and private runner evidence

The hosted proof's serial lane now uses `--leela-verify-plan PATH` together
with `--leela-jsonl PATH`. This is **verification-only ordinary serial**, not
shard `0/1`: it reconstructs and verifies the same full fingerprint (including
collected test order and each occurrence's ordered selectors), runs every
occurrence without partitioning, and retains its own live coverage timings.
A selector mismatch aborts before mutant dispatch; it does not switch serial
to the planner's tests or sealed deadlines. Successful completion writes the
existing byte-bound receipt with one member group containing all occurrences.
Shard lanes still use the sealed timings. Public event/receipt schemas and
ordinary commands without these flags are unchanged.

`--leela-runner-evidence PATH` exclusively creates a separate, flushed JSONL
sidecar. It is opt-in, not part of the public mutant-event schema. The hosted
proof requests it for every execution lane and binds its bytes and the completion
receipt bytes into the execution receipt. Each completed inner attempt includes:

- exact occurrence ID and full mutation identity, attempt number, and whether
  the attempt was mutated (clean controls retain the enclosing occurrence);
- requested ordered selectors and actual collected item order;
- last node ID/phase, first observed call-phase killer, computed deadline,
  deadline event state, exit/crash and elapsed time;
- cooperative timer arm/fire/cancel, protocol abort, alarm arm/interrupt, or
  disabled/unavailable/caller-owned alarm paths;
- a snapshot at the first deadline of phase/node/first killer and the main
  thread's module/function/line stack, without locals or source contents.

Collection, setup, call (including a blocked test wait), test teardown and session
teardown are distinct phases. Later cleanup cannot overwrite the deadline
snapshot. A deadline does not erase a previously observed call failure: the
verdict stays `killed`, but the sidecar still records the later deadline. A
failure caused by the interrupt itself is not a first killer. Attempts for
baseline work outside a mutation have a null occurrence. Files contain local
paths and operational diagnostics: retain privately with run artifacts, not in
Git. A worker that never returns cannot produce a completed-attempt record;
missing completion evidence remains a failure, not a timeout verdict. Caller-owned
alarms and non-main-thread/non-POSIX execution still have no hard interrupt cap.

### Review checkpoint for Pith cd06f3be-887c-4221-87ea-1baf8436217a

This repairs the proof entry point on base `5fcf022`, not the unexplained hosted
kill/timeout divergence. The reported historical 32/1302 disagreements and
occurrences #423/#980 are not resolved by local passing replays. No hosted rerun
or release is authorized by these tests. After review, the next real proof is a
fresh full plan on the repaired commit, ordinary verification-only serial,
both sequential shards, and both independently hosted shards, followed by the
existing exact-occurrence/verdict comparison. Retain the plan, completion and
execution receipts, private runner sidecars and job evidence outside Git.
Check selector verification/completion first; for each disagreement compare the
exact occurrence identity, selected/collected order, first killer, deadline
basis (live serial versus sealed shards), deadline phase/stack and watchdog
path. New code changes the self-check target set: do not assume old numeric IDs
identify the same occurrence, or reuse the old plan against changed sources.
A small fixture or a single-mutant replay is seam coverage, not hosted parity.
