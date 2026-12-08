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
The job is capped at 35 minutes, each pytest lane at 480 seconds, and runs all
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
/tmp/leela-probe-env/bin/python scripts/targeted_host_probe.py --evidence /tmp/fresh-selector-proof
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
