# cd06f3be: fresh hosted four-mutant diagnosis

## Status

**Sink-membership divergence reproduced and repaired in the branch observer.**
See [SINK-MEMBERSHIP.md](SINK-MEMBERSHIP.md) for causal red/green tests, exact
44-selector union across 1723 passing pinned-source tests, complete 1780-test
suite, limitations and operator handoff. No new hosted run was dispatched;
native full-fingerprint and four-mutant verification remain pending.
Historical evidence remains in [PLAN-CONTRACT.md](PLAN-CONTRACT.md) and
[OBSERVER-REPAIR.md](OBSERVER-REPAIR.md).

The ZIPs are byte-for-byte copies of the staged public evidence, validated
against `scripts/matched_replay_evidence.py:ARTIFACTS`. Internal seals, hashes,
lane receipts and exact identity mapping are verified before dispatch.
The unchanged selector-only preflight is **not** rerun.

Original IDs **423/980/131/257** map to fresh IDs **424/996/131/258**.

## Exact next operator action

From an existing clone of **markng/pytest-leela** with its normal authorized
GitHub `origin`, import the supplied bundle and push only this diagnostic branch:

```sh
git bundle verify /path/to/cd06f3be-fresh-diagnosis.bundle
git fetch /path/to/cd06f3be-fresh-diagnosis.bundle \
  refs/heads/work/cd06f3be-hosted-fresh-replay:refs/heads/work/cd06f3be-hosted-fresh-replay
git push origin refs/heads/work/cd06f3be-hosted-fresh-replay
```

This triggers `.github/workflows/fresh-four-diagnosis.yml` only on this branch.
Do not push main or modify #94, #98, required, release or scoring gates.
Using the normal authenticated GitHub CLI in that clone:

```sh
gh run list --repo markng/pytest-leela --workflow fresh-four-diagnosis.yml \
  --branch work/cd06f3be-hosted-fresh-replay --limit 1
# Set RUN_ID to that run; verify headSha equals the imported tip.
gh run view "$RUN_ID" --repo markng/pytest-leela --json headSha,status,conclusion,url
gh run watch "$RUN_ID" --repo markng/pytest-leela --exit-status
gh run download "$RUN_ID" --repo markng/pytest-leela \
  --name fresh-four-diagnosis --dir fresh-four-diagnosis
```

## Hosted execution contract

One native GitHub Ubuntu runner, Python **3.13.18**, uv **0.11.19**, locked
external dev+django environment. Setup creates a detached, untouched worktree at
`e98ce4b61bf2754c666c08edcdd29998c0fc3008`. Harness and output stay outside it. The regular external `scripts` package also
prevents child imports from resolving to the pinned namespace-only directory.
The real Shard resolver must accept the full fingerprint before narrowing.
A setup/version/fingerprint failure is a blocker, not permission to regenerate
the plan or substitute versions.

Exact workflow command (after setup):

```sh
PYTHONPATH="$RUNNER_TEMP/leela-source/src:$GITHUB_WORKSPACE" \
python -m scripts.fresh_hosted_diagnosis \
  --root "$RUNNER_TEMP/leela-source" \
  --inputs "$GITHUB_WORKSPACE/diagnostics/cd06f3be" \
  --output "$RUNNER_TEMP/fresh-four-diagnosis" --timeout 950
```

Lanes run serially on one runner: serial, planned-0, planned-1. Failed lanes
retain evidence and remaining lanes are still attempted. The 950-second outer
budget is **not** an individual mutant timeout. Each lane keeps the runner's
existing `max(2 * sum(test_times) + 1, 5)` calculation: serial uses fresh live
baseline times; planned lanes use sealed times. There is no deadline override.
Historical actual per-attempt deadlines cannot be reconstructed.

`diagnosis.json` joins exact identities, actual attempts (including confirmation),
last actual test/phase, deadline snapshots and individual deadlines, verdicts,
and fresh serial/planned selection/verdict comparisons. Raw selections, attempts,
logs, stacks and execution receipts are uploaded on failure too. Missing data
remain missing. Expected nonzero full-shard guards are retained; this bounded
run never issues a full-shard completion receipt.

All observations are **fresh**. Historical predecessor fidelity is unavailable;
neither local tests nor fresh hosted data prove original host/process parity.

## Next diagnostic: deadline inputs and bounded timing

See [DEADLINE-DIAGNOSIS.md](DEADLINE-DIAGNOSIS.md) for the exact serial/live versus
planned/sealed deadline route, negative empty-sidecar regression, independently
flushed deadline-time stacks and the two-cell same-selector mutant-131 result.
This step does not reproduce the hosted timeouts or establish historical parity.
The branch workflow now runs only that bounded timing probe, not another matrix.
