# Balamut ordering results

[Protocol, definitions and reproduction](README.md) · [Published replay](data/published.csv) · [Paired uncertainty](data/published-paired.csv) · [Branch replay](data/current.csv) · [Live checks](data/live)

**Keep native order as the default.** Try change-first followed by the branch's cheap heuristic as an opt-in review mode. Its strongest signal here is fast discovery of gaps exposed by the fix's own regression tests. Evidence for finding faults *before* a fix is much thinner. For the usual covered-mutant workload, keep historical substitution rates in the comparison.

## Independent reference

We restored all 325 fixes from 26 projects in [Balamut's PyMutBench](README.md) corpus 1.0, results 2026.11, harness 0.2.0, oracle bug/1 (`ecd9f95dcc8ee860`). Upstream's report and figures rebuilt byte-for-byte. The published default pytest-leela 0.9.0 inventory contains 7,736 in-scope emissions, 292 in excluded noise regions, 7,444 scheduled and 7,262 distinct edits within fixes. The oracle killed 6,350 emissions, passed 1,088 and marked six unresolved after external process kills. None of those six trained the model. The oracle excluded unstable baseline failures on two fixes. No emitted status identified a compiler-equivalent edit. A survivor alone cannot establish behavioural significance.

There were 1,069 distinct survivors across 180 fixes. Of those edits, 662 were covered by at least one existing test. A regression test confirmed a gap twice for 249 edits across 93 fixes. For 96 of those edits across 22 fixes, Balamut also demonstrated a surviving counterpart before the fix. Upstream reports default pre-fix detection of 22/325 (6.8%, project bootstrap 95% interval 3.6–10.5%). Every permutation retains exactly that eventual inventory and evidence. We study when it appears.

![Historical PyMutBench discovery by elapsed time](data/published.svg)

Mean seconds to the first distinct discovery on fixes containing that outcome. AUC is normalized survivor recall integrated over elapsed time, higher is better. Each random row averages 30 seeds. All strategies rank the same emissions. The covered column changes only what counts as a discovery.

|Published inventory|First|New|Covered|50%|90%|95%|AUC|First regression witness|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|Native|34.06|34.21|45.20|92.20|155.27|160.18|.415|62.68|
|Random|35.25|35.42|44.40|95.53|165.78|171.12|.384|51.95|
|Cheap|25.24|25.34|32.59|75.00|147.35|154.08|.492|49.01|
|Cheap without operator rates|24.35|24.46|37.81|70.86|139.54|149.00|.518|44.30|
|Change then cheap|25.02|25.13|34.32|72.41|144.70|151.03|.505|23.83|
|Change then sparse|25.77|25.89|44.59|76.15|143.67|151.46|.482|23.01|
|Adaptive|25.23|25.34|34.40|70.75|140.61|149.45|.502|47.30|
|Cost|28.45|28.57|34.72|83.78|154.46|159.44|.454|49.77|
|Naive Bayes|23.00|23.10|41.31|71.09|137.83|145.94|.513|35.70|

* **The target changes the winner.** With strictly earlier within-project training, naive Bayes saved 11.05 seconds to the first survivor (paired 95% project interval 4.65–18.99). Among 149 fixes with covered survivors, cheap saved 12.61 seconds (5.07–20.97), while the classifier's interval included zero. Sparse alone took 54.40 seconds here. Prioritizing uncovered edits can delay the first covered gap.
* **History is uneven.** Removing known-survivor priority had negligible effect. These fixes rarely revisit an unchanged function. Removing operator rates helped aggregate discovery but slowed covered discovery. Removing coverage reduced cheap AUC to .465 and removing boundary priority reduced it to .484. Adaptive promotion improves the middle of the curve and cannot help the first hit. The historical cost estimate lost to cheap on both first discovery and AUC.
* **Change is useful in review.** Change then cheap saved 38.84 seconds to a confirmed regression witness (17.49–76.35). Change then sparse found one in the first ten emissions on 90 fixes vs 68 native. The changed-line signal has a built-in advantage here because fixes define the scope and new regression tests exercise them. Only 13 of the 96 strict pre-fix edits started on changed lines. Change then cheap found a strict witness in ten emissions on 18 fixes vs 16 native, and in three distinct survivors on 16 vs 15. Random averaged 17.7 and 17.7 respectively. These small differences do not justify a default.
* **Times are conditional.** Mean replay total across all 325 fixes was 114.87 seconds per fix including ranking. The discovery columns exclude fixes without that outcome, so later milestones can exceed the unconditional mean total. Fixed historical costs cannot demonstrate faster completion. Project intervals are exploratory and these methods were compared on the same corpus.

## Regenerated experimental branch

We ran the pinned adapter on pytest-leela 0.26.5 at `5bd7019` with defaults across all 325 fixes. All 8,608 in-scope emissions materialized. Balamut's noise rules excluded 325, leaving **8,283 emissions** (8,273 distinct edits). Of these emissions, 7,118 were killed, 1,158 survived and seven remained unresolved after external process kills. Among distinct edits there were 1,157 survivors on 187 fixes, 714 covered survivors on 158 fixes and 281 confirmed regression witnesses on 100 fixes. Pre-fix evidence is tool-version-specific, so we report it only for the published inventory.

![Regenerated discovery curves](data/current.svg)

|Branch inventory|First (s)|Mean slot|Covered (s)|50% (s)|95% (s)|AUC|First witness (s)|Witness slot|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|Native|34.41|7.46|42.41|101.29|179.75|.419|71.05|14.19|
|Random|35.02|6.63|44.66|104.22|187.67|.390|59.51|10.85|
|Cheap|25.65|3.21|33.77|85.37|169.52|.488|57.16|8.06|
|Change then cheap|23.57|3.16|37.26|83.28|165.36|.509|24.95|3.29|
|Naive Bayes|22.23|2.96|43.67|78.37|162.24|.517|38.57|6.71|

First new and first survivor coincided across these schedules. Mean total was 129.70 seconds per fix, with mean ranking time below one millisecond for each displayed strategy. [Full results](data/current.csv) include all 15 methods. [Paired project intervals](data/current-paired.csv) put the classifier's first-survivor saving at 5.51–20.67 seconds. Its covered-only change was inconclusive, as was cheap's covered-only gain on this inventory. Change then cheap found a witness within ten emissions on 95 fixes vs 70 native. It saved 46.09 seconds on average among witness-bearing fixes (17.65–86.36).

**Audit and sensitivity.** Of the distinct edits, 7,107 overlapped the published Leela inventory with identical verdicts and witness labels. Other edits could match the multi-tool oracle for the same fix. Ten scheduled edits matched exact oracle hashes with no corresponding union source row. All ten had recorded kills. For 13 edits across nine fixes, only coverage-gated tools had supplied origins, so we ran the oracle locally with the new Leela origin. All 13 survived. Two initial cattrs baseline attempts failed to finish under load. The successful retry and independent confirmation each passed all 938 old tests and reproduced the same regression TypeError. Rich's environment-sensitive broken-pipe test passed locally despite failing upstream. Pre-excluding that unstable test restored the published 856-test inventory.

The local timings were sometimes much slower. A [second analysis](data/current-reference.csv) removed all nine supplemented fixes from both training and evaluation. On the remaining 316 fixes, first survivor improved from 33.25 seconds to 22.02 with naive Bayes, covered discovery from 40.90 to 31.69 with cheap, and first witness from 52.75 to 24.15 with change then cheap. These two inventories share many cases and provide a sensitivity check. Independent replication requires new cases. Before shipping, test the classifier and change-first tie breakers on new chronological native runs with representative project caches.

## Fresh paired checks

We ran the reference oracle on four deliberately selected witness-bearing fixes with the current adapter, one worker and fresh worktrees per arm. All 21 native indices, edit IDs, verdicts and regression failure maps agreed across arms (42 judgments), and statuses matched the historical union. Witness here means the fix test failed on a surviving edit in both arms. Each cell includes setup. The two numbers give native order followed by change then sparse.

|Fix|Tests|Edits|First witness slot|First witness seconds|Total seconds|
|---|---:|---:|---:|---:|---:|
|toolz d2eba0374a45|187|2|1 → 1|34.0 → 44.5|45.6 → 56.8|
|python-semver 15aa6a67738e|328|3|2 → 1|99.7 → 44.0|116.7 → 80.2|
|cachetools b34643f37174|367|5|3 → 1|79.9 → 66.1|120.0 → 139.8|
|boltons 8789df2cc35a|484|11|1 → 1|93.2 → 94.2|511.1 → 615.6|

Toolz had identical schedules yet differed by eleven seconds. Concurrent regeneration and one pair per case limit wall-time inference. Cachetools found the first witness earlier while taking longer overall. These checks exercise Balamut's own test ordering. See the [native engine study](../findings.md) for Leela test selection, warm/cold caches and verdict sensitivity.
