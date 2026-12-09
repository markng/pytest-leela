# Plan-contract audit — cd06f3be

Branch `work/cd06f3be-hosted-fresh-replay`, started at
`1a4c4d3dcce51fe8ead1d45a701ab676f11d87c1`. No library/main/release changes.

## Evidence boundary

Ticket-supplied run **48212715011**: 1723 baseline passes per lane, 1326 runnable /
54 pruned, plan refusal in each lane, no targeted mutation and no outer timeout.
That is a **plan mismatch**, not a timeout. Its raw local fingerprint preimages
were not supplied here. No new hosted run, root-cause attribution or four-verdict
parity is claimed.

The shared contract was reconstructed exactly from verified staged
`selectors-48190214004.zip` and untouched source
`e98ce4b61bf2754c666c08edcdd29998c0fc3008`. Its digest equals the sealed value:

```
7be79a224efdc7eb3ba3761ab58e3d8d9e016c3209883aa0ab8d2ffc38ca8f12
```

This binds all 1723 ordered IDs and 1326 occurrence/node-type and ordered-selector
rows, runtime/distributions, config, ordered targets/modules, and project
Python/config hashes. Matching runnable counts alone proves none of that parity.

## Focused isolation before broader tests

* Nine unchanged timeout tests: old external observer's sealed plan, new observer
  verification; initial + baseline pass, exact selectors equal, no dispatch.
* All **221 runner tests**, same pinned source, old observer plan, new observer
  verification: initial + baseline pass, **64.06s**, exact ordered IDs/selectors
  equal. This does **not** justify blaming/changing the observer.
* Early local source-under-`/work` experiments selected ancestor `/work` rootdir
  with an existing plan artifact under that ancestor; baseline USAGE_ERROR.
  External `/tmp` artifact paths selected the intended root and passed. This
  local-path confound is not attributed to the hosted failure or to timeout.
* Local Python **3.13.13**, not hosted **3.13.18**. No runtime substitutions in
  actual verification. Planner runtime is used only to reconstruct its historical
  preimage, which must reproduce the complete sealed digest.

## Implementation, not a speculative parity fix

`scripts/plan_contract.py` accepts a reconstructed reference only if its digest
matches the sealed fingerprint. During real `ReplayDispatch.resolve`, a scoped
observer records the real resolver's digest input, returns its digest unchanged,
and restores it even on exception. This occurs after the real baseline; it does
not change coverage, selectors, target membership or verification decisions.

Every lane retains `<lane>.selection.json.contract.json`, including on refusal:
actual local preimage, shared/local fingerprints, and every unequal named field
with exact values. No selector sorting/filtering. Reconstruction failure is
explicit (`differences: null`, reason), never false equality. Lane receipts hash
the audit; `diagnosis.json` retains it.

The new pytest-describe reproducer runs real pytest subprocess entrypoints:
planner + serial + two planned controls, then reverses selectors without editing
source. All three lanes report **only `selectors`**, with exact values, and real
guards refuse before dispatch. Events remain empty; no completion receipts or
outer timeouts. Matching controls execute only the requested exact identity and
retain the real incomplete-full-shard guard. Tests cover all 15 contract fields,
exception cleanup, sealed reconstruction and summary retention.

## Validation

uv 0.11.19, locked dev+django dependencies, Python 3.13.13; no production install.

* Focused diagnostic files: **74 passed, 79.06s**.
* Complete suite in batches, no exclusions:
  * `tests/leela/describe_*.py`: **1217 passed, 87.68s**.
  * `tests/leela/test_*.py`: **298 passed, 58.70s**.
  * `tests/test_*.py tests/target`: **263 passed, 74.34s**.
  * Total **1778 passed**.
* Final contract + fresh-driver tests, including summary assertion:
  **24 passed, 6.60s**.
* `git diff --check`: clean.

`local-contract-audit.zip` retains logs, shared preimage, observer comparison,
and real fixture plans/requests/logs/receipts/selections/attempts/audits.
SHA-256: `d4a61a228639ebaf023bcca99dae36e7e51ca7a51176d2d4a55614345c9ab715`.

## Remaining blocker / existing protected handoff

The actual hosted local preimages are still needed to identify which contract
fields differ in run 48212715011's scenario. Existing failure text cannot
identify that field. Do not patch selectors, ignore helper source hashes, relax
runtime matching, regenerate/replace the shared authority, or infer a timeout.

The existing protected publication route should verify branch custody, then run
the unchanged hosted workflow against this branch. Its source pin, immutable
input hashes, 950s external lane cap, exact six-field target identities and
#94/#98 holds remain unchanged. Inspect the new three contract sidecars first.
If a lane refuses, retain its exact differences; that is root-cause evidence,
not four-mutant parity. If all resolve, inspect actual attempts/confirmations,
ordered selectors, deadlines and all four verdicts. Retain the bounded versus
full-shard-completion distinction.
