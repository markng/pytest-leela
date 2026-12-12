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
