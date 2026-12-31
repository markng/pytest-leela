# Which mutants should run first?

**Keep the existing default.** The most promising follow-up is an opt-in stable sort by verified prior survivor, then historical substitution survival rate, with lower coverage breaking ties. It requires very little work once the inventory exists. Track discovery of *new* survivors separately. Returning familiar findings early can hide regressions in the metric that matters to someone reviewing a change.

[Reproduction and definitions](README.md) · [Full comparisons](tables.md) · [Paired differences](data/paired.csv) · [Raw data](data)

![Cumulative survivor recall over elapsed seconds](curves.svg)

## What was tested

The chronological pilots used 250 earlier mutants, of which seven timed out, and 306 evaluation mutants. Training used earlier definitive results only. The two Leela targets had no earlier labels. Each run covered a complete selected file with its ordinary selectors and Leela's existing first-killer optimization. Pilot counts are reporting outcomes, with timeouts listed separately even though the legacy ratchet counts them as kills.

|Target and revision|Runnable|Killed|Survived|Timeout|Error|Earlier surviving fingerprints still present and surviving|
|---|---:|---:|---:|---:|---:|---:|
|python-slugify 8.0.1 → 8.0.4|42|37|5|0|0|0|
|cachetools 6.0.0 → 6.2.0|172|151|12|9|0|6|
|inflection 0.5.1 → 0.6.1|53|52|1|0|0|1|
|Leela 0.26.5 resources|24|24|0|0|0|0|
|Leela 0.26.5 config|15|15|0|0|0|0|

The all-killed Leela cases establish no discovery advantage. Slugify's enclosing functions changed between releases, so all five fingerprints were new even though similar sites survived previously. Inflection's only survivor looks equivalent. Cachetools is the one mixed known/new case. A larger corpus with independent new failures is needed before choosing a default.

## What replay suggests

The [tables](tables.md) include each signal by itself, individual removals, two alternate weightings, and 30 random seeds. The comparisons below use the recorded baseline intervals and precomputed source features. They estimate ranking effects, with real timing addressed separately.

* **Historical substitution rates matter.** On cachetools the cheap strategy raised AUC from 0.546 to 0.873 and brought the first new fingerprint from 83.5 to 42.3 seconds. Removing the operator rate dropped AUC to 0.695 and delayed the first new fingerprint to 157.6 seconds. Removing exact prior survival reduced overall AUC to 0.849 but improved first new to 36.5 seconds. The boundary tie breaker made no material difference in either library. Coverage improved cheap AUC by about 0.015 on slugify and 0.006 on cachetools.
* **Static signals do not transfer uniformly.** Static alone reached 0.654 on slugify and 0.569 on cachetools. Removing the broad operator-family flag from the combined score helped both. Removing code-change evidence hurt cachetools (0.753 to 0.606), while removing test-change evidence hurt slugify (0.678 to 0.621) and helped cachetools. Assertion and mock counts showed little incremental value here. This corpus has limited mocking. The evidence does not justify removing tests from consideration.
* **Weighting and feedback matter.** Raising the historical weight from 50% to 80% helped cachetools but reduced slugify AUC. Adaptive promotion after a survival reduced combined AUC from 0.678 to 0.615 on slugify and from 0.753 to 0.731 on cachetools. Prioritizing an entire enclosing function can displace stronger candidates elsewhere.
* **Learning was data-starved.** A regularized classifier trained on just six and seven positive examples respectively scored about 0.60 and 0.65. Dividing its estimated probability by predicted runtime reduced those scores to about 0.47 and 0.58. On cachetools it nevertheless improved time to the first new survivor from roughly 188 seconds to 88. Inflection lacked enough positives and used the baseline fallback. Model scores have not been calibrated out of sample.
* **Execution cost is a separate objective.** Dividing the combined score by a runtime estimate helped first-new discovery on cachetools (160 to 49 seconds), with lower overall AUC. On slugify, median survivor discovery moved from 8.5 to 21.9 seconds. Collection timings do not capture early termination or the whole dispatch cost.

## Verification and discrepancies

Every measurement retains the original ID, selected node IDs, execution sequence and raw reporting status. The [audit](data/discrepancies.json) compares each trace to its own project pilot. The [paired file](data/paired.csv) also compares strategies to contemporaneous baselines. Equal totals are insufficient.

* **cachetools** had 12 survivors and nine timeouts in both the pilot and first cheap run, yet #54 went from survival to timeout, and #147 went from timeout to survival. Their selectors were identical. Both timeout calls took over six seconds against a five-second minimum budget. Both directly materialized mutants passed all 220 tests in separate processes. This supports timing sensitivity without proving its cause. The timing claims for these two runs are conditional on different discoveries. Keep them out of any parity-qualified speedup.
* **RRCache #70** survived with nine selected tests in the pilot and six in the cheap run. The selection is computed before ranking. An [unmutated trace](data/rr-coverage.txt) reproduced varying line coverage across eviction seeds. Repeating seed 17 produced the same selection. Setting PYTHONHASHSEED alone does not seed random.choice.
* **Inflection** selected the same 517 node IDs for 17 fallback mutants, but two uncountability examples swapped positions in some runs. With PYTHONHASHSEED=0, executing the source compiled directly iterates species before rice. Serializing and deserializing that code with marshal reverses them. The parametrization iterates a set. See [order differences](data/selector-order.json). No selector is removed to normalize the result.

### Which survivors represent real gaps?

Fresh git archives, hand-edited source and new Python processes avoided the engine's import hook. The [slugify probes](data/python-slugify-witness.txt) exposed changed whitespace handling (#4), a missing truncated result (#10), lost replacements (#37), and unexpected separator stripping (#38). Each mutant passed all 82 upstream tests. #15 passed too, with no behavioral witness. The exact-length branch may append a separator that is subsequently stripped. Its equivalence remains unresolved.

The [cachetools probes](data/cachetools-witness.txt) show #54 evicting the more frequently accessed item, and #70 raising KeyError during a second eviction after deleting the first entry. The probes did not establish a difference for #147. The remaining cachetools survivors were not classified. The [inflection probe](data/inflection-witness.txt) confirms #41 passes all 517 tests. Its fallback return follows a catch-all end-of-string rule, so it appears unreachable under the default rules. Moving this survivor from position 42 to 1 does not establish actionable value.

## Model-assisted ordering

The small local models had prohibitive latency on this shared four-CPU environment. The Qwen2.5 0.5B Q4_K_M request timed out at 180.19 seconds. The server was stopped and no valid scores were obtained. Two SmolLM2 135M Q4_K_M batches took 179.83 and 241.63 seconds for 1,869 input and 325 output tokens combined. Every one of 16 returned scores was 0.5. The server was stopped during batch three, leaving 26 candidates in deterministic fallback. Both complete batches hit the independent hint cache on the second pass. External API charges were zero for local inference. Host compute cost is unknown. Token usage for interrupted requests is unknown.

On slugify, the partial cold model replay took about 472 seconds including 433 seconds of setup and inference, compared with 39 seconds for baseline. Warm hints preserved baseline order. Hybrid AUC of about 0.61 warm reflects the heuristic and missing-score handling. There is no evidence that the constant model predictions contributed discrimination. The GitHub Models endpoint returned HTTP 200 with plain OK instead of a completion. The gpt-4o-mini files are failure traces only, with unknown token use and billing. No model quality claim follows from an unavailable endpoint.

## Recommendation

Run a larger preregistered chronological experiment with an isolated timing host, a fixed test random seed and explicit reports for new, known and independently witnessed survivors. Keep the cheap ranking and a version omitting exact history as candidates. Require inventory and per-ID parity across repetitions before rollout. Investigate deadline variability separately. Avoid extra source scans, online adaptation, learned models and blocking remote inference in the default path on this evidence. No prediction should short-circuit a verified test.
