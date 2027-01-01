# Which mutants should run first?

[Balamut real-fault follow-up](balamut/findings.md) · [Balamut protocol](balamut/README.md)

**Keep the existing default.** The most promising follow-up is an opt-in stable sort by verified prior survivor, then historical substitution survival rate, with lower coverage breaking ties. It requires very little work once the inventory exists. Track discovery of *new* survivors separately. Returning familiar findings early can hide regressions in the metric that matters to someone reviewing a change.

[Reproduction and definitions](README.md) · [Full comparisons](tables.md) · [Paired differences](data/paired.csv) · [Raw data](data)

![Cumulative survivor recall over elapsed seconds](curves.svg)

## What was tested

There are 369 replay comparisons and 51 further live runs with 2,880 completed mutant executions. The chronological pilots used 250 earlier mutants, of which seven timed out, and 306 evaluation mutants. Training used earlier definitive results only. The two Leela targets had no earlier labels. Each run covered a complete selected file with its ordinary selectors and Leela's existing first-killer optimization. Pilot counts are reporting outcomes, with timeouts listed separately even though the legacy ratchet counts them as kills.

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

## What changed in live runs

All 38 slugify validation runs matched all 42 fingerprints, per-ID verdicts and selector memberships. Four cold/warm pairs per primary method ran with the same scheduling seed 17 for random. These are medians in seconds. A witnessed survivor has an independently demonstrated difference in behavior. Five survivors make the 90th and 95th percentiles both the last one.

|Method|Cache|First|First witnessed|50%|95%|AUC|Total|
|---|---|---:|---:|---:|---:|---:|---:|
|Baseline|cold|11.61|11.61|19.83|33.30|0.379|34.82|
|Random|cold|8.07|8.07|17.56|22.22|0.419|28.53|
|Cheap|cold|3.37|4.45|6.34|30.05|0.707|32.43|
|Combined|cold|7.12|7.80|9.00|27.10|0.649|38.35|
|Baseline|warm|7.43|7.43|13.33|24.97|0.411|26.99|
|Random|warm|7.29|7.29|15.33|19.52|0.436|25.89|
|Cheap|warm|3.97|4.89|6.07|29.12|0.711|31.37|
|Combined|warm|3.87|4.48|5.39|29.13|0.728|40.96|

Cheap improved first discovery in 8/8 pairs, combined in 7/8, random in 3/8. The median paired improvement for cheap was 6.67 seconds cold and 2.29 seconds warm. These are differences within pairs, so they need not equal differences between the table medians. In the two instrumented repeats, each cold run loaded zero killer hints and each warm run loaded 35. The cheap strategy took a median 15 ms to rank cold and 23 ms warm. Combined took 3.00 and 1.09 seconds respectively, including test-source processing. The first two repeats used the initial extractor. Later repeats reused parsed test definitions. The cheap follow-up for the first two pairs ran separately. The final two repeats ran all four methods together in forward and reverse sequence.

The one-off cold checks of static, history, learned, learned-cost, adaptive and cost ran through the actual engine as well. Static and history AUC were 0.680 and 0.694. Learned reached 0.635 and learned-cost 0.504. Adaptive reached 0.676 on this single run. The seeded random strategy had a better median time to the last survivor than cheap in both cache states. Ranking gains early in the run do not imply faster completion.

Inflection matched all 53 verdicts and selector memberships across eight validations. The combined method found the only survivor earlier in all four pairs, with little practical value given the likely equivalence. This is a useful warning about optimizing raw discovery counts.

These are descriptive results. The host had a four-core quota, and projects, ordinary tests and local inference overlapped. Each mutation run was internally serial. Baseline cold first discovery on slugify ranged from 6.91 to 16.40 seconds. The small samples, changing host load, pilot-informed follow-up and concentration of survivors in a handful of functions preclude strong significance or throughput claims. See the [full ranges](tables.md) and individual [curves](data/metrics.csv).

## Verification and discrepancies

Every measurement retains the original ID, selected node IDs, execution sequence and raw reporting status. The [audit](data/discrepancies.json) compares each trace to its own project pilot. The [paired file](data/paired.csv) also compares strategies to contemporaneous baselines. Equal totals are insufficient.

* **cachetools** had 12 survivors and nine timeouts in both the pilot and first cheap run, yet #54 went from survival to timeout, and #147 went from timeout to survival. Their selectors were identical. Both timeout calls took over six seconds against a five-second minimum budget. Both directly materialized mutants passed all 220 tests in separate processes. This supports timing sensitivity without proving its cause. The timing claims for these two runs are conditional on different discoveries. Keep them out of any parity-qualified speedup.
* **RRCache #70** survived with nine selected tests in the pilot and six in the cheap run. The selection is computed before ranking. An [unmutated trace](data/rr-coverage.txt) reproduced varying line coverage across eviction seeds. Repeating seed 17 produced the same selection. Setting PYTHONHASHSEED alone does not seed random.choice.
* **Inflection** selected the same 517 node IDs for 17 fallback mutants, but two uncountability examples swapped positions in some runs. With PYTHONHASHSEED=0, executing the source compiled directly iterates species before rice. Serializing and deserializing that code with marshal reverses them. The parametrization iterates a set. See [order differences](data/selector-order.json). No selector is removed to normalize the result.

### Cachetools follow-up

Both seeded pairs matched on the inventory and the selected test IDs within each pair. Both still differed from the unseeded pilot in #70 coverage and #147 survival. The first pair with Python random seed 17 used separate cold starts and identical minimal environments. Both arms produced exactly 151 kills, 13 survivors, eight timeouts and zero errors on the same 172 IDs, with identical per-ID outcomes and selector membership. Baseline versus cheap recorded 118.77 versus 14.34 seconds to first, 118.77 versus 30.89 to first new, 187.54 versus 24.61 to half, and 229.49 versus 59.57 to 95%. AUC rose from 0.333 to 0.803. The total fell from 262.89 to 164.92 seconds, but even pre-ordering setup fell from 22.43 to 12.42 seconds. This is not a controlled estimate of throughput improvement.

The second seeded pair reversed strategy order. The same 13 survivors were found, but four of 172 verdicts differed. First discovery was 40.13 seconds baseline versus 3.87 cheap, and first new was 40.13 versus 8.30. Total time went the other way, 107.42 versus 116.50. The cheap arm timed out on #93, #95, #96 and #99 where both seeded baselines killed them. Exclude this pair from parity-qualified conclusions. We independently applied each TTLCache edit and ran two covering tests in fresh processes. Both tests passed on the original. On every mutant, test_decorator_needs_rlock exceeded five seconds waiting in the cache decorator and test_ttl failed immediately. See [isolated test results and stacks](data/ttl-check.txt). This proves that the same mutant can either time out or be killed depending on which test executes first. The harness recorded selector membership but not the actual first inner test, so the explanation for those particular runs remains a hypothesis. The outer scheduler never changes inner test order itself.

### Which survivors represent real gaps?

Fresh git archives, hand-edited source and new Python processes avoided the engine's import hook. The [slugify probes](data/python-slugify-witness.txt) exposed changed whitespace handling (#4), a missing truncated result (#10), lost replacements (#37), and unexpected separator stripping (#38). Each mutant passed all 82 upstream tests. #15 passed too, with no behavioral witness. The exact-length branch may append a separator that is subsequently stripped. Its equivalence remains unresolved.

The [cachetools probes](data/cachetools-witness.txt) show #54 evicting the more frequently accessed item, and #70 raising KeyError during a second eviction after deleting the first entry. The probes did not establish a difference for #147. The remaining cachetools survivors were not classified. The [inflection probe](data/inflection-witness.txt) confirms #41 passes all 517 tests. Its fallback return follows a catch-all end-of-string rule, so it appears unreachable under the default rules. Moving this survivor from position 42 to 1 does not establish actionable value.

## Model-assisted ordering

The small local models had prohibitive latency on this shared four-CPU environment. The Qwen2.5 0.5B Q4_K_M request timed out at 180.19 seconds. The server was stopped and no valid scores were obtained. Two SmolLM2 135M Q4_K_M batches took 179.83 and 241.63 seconds for 1,869 input and 325 output tokens combined. Every one of 16 returned scores was 0.5. The server was stopped during batch three, leaving 26 candidates in deterministic fallback. Both complete batches hit the independent hint cache on the second pass. External API charges were zero for local inference. Host compute cost is unknown. Token usage for interrupted requests is unknown.

On slugify, the partial cold model replay took about 472 seconds including 433 seconds of setup and inference, compared with 39 seconds for baseline. Warm hints preserved baseline order. Hybrid AUC of about 0.61 warm reflects the heuristic and missing-score handling. There is no evidence that the constant model predictions contributed discrimination. The GitHub Models endpoint returned HTTP 200 with plain OK instead of a completion. The gpt-4o-mini files are failure traces only, with unknown token use and billing. No model quality claim follows from an unavailable endpoint.

### Batch design

An offline pass measured actual serialized messages without sending additional code. Across the three external projects, grouping up to eight mutants by function needed 89 calls and 135,327 bytes, by class 41 calls and 85,109 bytes, and by module 35 calls and 78,661 bytes. For cachetools, module batching mixed functions in 21/22 requests. Four single-function batches missed test snippets because the source lookup does not resolve every inherited test. No fixture text was detected in these specific benchmark prompts. A synthetic test covers direct conftest fixture inclusion. Smaller request counts alone do not establish better model accuracy.

## Recommendation

Run a larger preregistered chronological experiment with an isolated timing host, a fixed test random seed and explicit reports for new, known and independently witnessed survivors. Keep the cheap ranking and a version omitting exact history as candidates. Require inventory and per-ID parity across repetitions before rollout. Investigate deadline variability separately. Avoid extra source scans, online adaptation, learned models and blocking remote inference in the default path on this evidence. No prediction should short-circuit a verified test.
