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
