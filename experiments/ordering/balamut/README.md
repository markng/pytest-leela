# Predictive ordering on Balamut

[Results and interpretation](findings.md) · [Raw inputs, orders, outcomes and summaries](data)

Source: The PyMutBench contributors, [PyMutBench, corpus 1.0, results 2026.11, harness 0.2.0](https://github.com/prostomarkeloff/balamut/tree/5a123021af28b8555e0005532568eb24651bdd96/bench), oracle bug/1, published fingerprint `ecd9f95dcc8ee860`. The derived benchmark data retain the upstream [MIT notice](data/LICENSE). This is a scheduling experiment with the real-fault track, independent of the leaderboard.

## Replay without external dependencies

From the Leela root on Python 3.12 or newer, run

```sh
python -m experiments.ordering.balamut.replay published current
python -m experiments.ordering.balamut.compare published current
python -m pytest tests/leela/describe_balamut_replay.py
```

Inputs are gzip JSON Lines, one record per fix. Each row has a native index, source-edit ID (`aid`), history key (`id`), observable features, status, oracle seconds and witness flags. The corresponding `-runs` files contain every ordered list of indices and its metrics. Join by bug and native index. Replaying changes measured scheduling times. CSVs aggregate within each method, with 30 equally weighted random seeds per fix. Paired CSVs give differences from native order with exploratory 95% percentile intervals from 2,000 project-block resamples (seed 17, average seed differences within fix first). These intervals express variation between sampled projects, with no correction for trying multiple strategies.

## Rebuild the inputs

Use a fresh workspace. The following commands use CPython 3.14.10 as in the pinned release. Run them from this branch. Regeneration can take a long time. Use a new output directory when changing Leela, since the generator resumes existing per-fix files.

```sh
work=$(mktemp -d)
git clone https://github.com/prostomarkeloff/balamut "$work/balamut"
git -C "$work/balamut" checkout 5a123021af28b8555e0005532568eb24651bdd96
bench="$work/balamut/bench"
uv venv --python 3.14.10 "$work/driver"
py="$work/driver/bin/python"
uv pip install --python "$py" -e . pytest==9.2.0 pytest-describe==3.2.0
export PMB_WORK="$work/pmb"
export PYTHONPATH="$bench:$bench/pymutbench/adapters:$PWD"
(cd "$bench" && "$py" -m pymutbench.restore --results results)
out="$PMB_WORK/out"
"$py" -m experiments.ordering.balamut.corpus "$out" "$bench/results"
"$py" -m experiments.ordering.balamut.generate "$out/gen" "$work/generated"
"$py" -m experiments.ordering.balamut.corpus "$out" "$bench/results" "$work/generated"
```

The old adapter wrote one artifact per origin. Restore native numeric order from the origin, since the exported file itself is sorted by artifact. For the branch, run Balamut's default Leela adapter on the complete fixed versions of the scoped files, recording the Leela fingerprint alongside each attempted application. Use the harness's own AST/bytecode materializer, scope and noise rules. No project-specific operator overrides. Reapply each available union edit and check its artifact hash. A small number of oracle entries lack a union record. For these, use the newly materialized artifact hash directly and retain an `oracle_only` flag. Validate published per-fix emissions, unique survivors, witnesses and pre-fix counts against upstream. A match requires the same bug, path and mutant bytes. Another tool may have contributed the identical artifact to the union.

## Fresh checks

These run external project tests. Use an isolated disposable environment. The driver uses upstream worktrees, the subject's test roots and import-origin checks. The local checks use virtual environments. Official benchmark runs use container images. The branch's native Leela runs are documented [separately](../findings.md).

```sh
subs="$work/subjects"
mkdir -p "$subs"
prepare_subject() {
  project="$1"
  repo=$("$py" -c "from pymutbench.subjects import SUBJECTS;print(SUBJECTS['$project'].repo)")
  git clone "https://github.com/$repo" "$subs/$project"
  uv venv --python 3.14.10 "$subs/$project.venv"
  uv pip install --python "$subs/$project.venv" -r "$bench/env/subjects/$project.txt"
}
for project in toolz python-semver cachetools boltons; do prepare_subject "$project"; done
oracle="$subs/toolz.venv/bin/python"
uv pip install --python "$oracle" toolz==1.1.0
"$py" -m experiments.ordering.balamut.live "$out/gen" "$work/generated" "$oracle" \
  toolz@d2eba0374a45="$subs/toolz" python-semver@15aa6a67738e="$subs/python-semver" \
  cachetools@b34643f37174="$subs/cachetools" boltons@8789df2cc35a="$subs/boltons"
```

All four use the same pinned test dependencies. Toolz needs distribution metadata. Source imports come from each temporary worktree. Each arm gets a fresh oracle, including coverage, killer history and subset cache. Arm order alternates by fix. For these checks use the complete generated in-scope file before report noise exclusions.

Some historical union edits have only coverage-gated origins. Their published status is `gated_out`, which supplies no verdict for a new, ungated Leela origin. The optional supplement appends the real Leela origin to those artifacts, pre-excludes the same unstable historical tests as the recorded oracle, validates historical and regression baselines, judges them, then rechecks candidate witnesses with a new oracle. To repeat it, move the existing data/supplement directory aside, call `prepare_subject` for the other projects named in its filenames, run the following and repeat the current corpus export and replay.

```sh
"$py" -m experiments.ordering.balamut.supplement "$out/gen" "$work/generated" "$subs"
```

The `current-reference.csv` sensitivity analysis rebuilds history and aggregates using only fixes with entirely published timings.

## Reading the metrics

* Every permutation includes every emission in that benchmark cell, including duplicates. Each costs its recorded duration. Only the first occurrence of each distinct surviving artifact earns discovery credit. A missing judgment or coverage feature keeps the whole cell out of timed comparison. Unresolved executions cost time and supply no training labels.
* `s` means all survivors. `covered` requires at least one old test covering the edit. `new` excludes previous surviving fingerprints. `w` requires survival and the same attributed fault test failing on two oracle judgments, using the upstream purity labels. `pre` additionally requires the published Leela counterpart surviving on the buggy parent. This last field is unavailable for the regenerated inventory.
* `First`, `Slot`, `50pct`, `90pct`, `95pct` and `AUC` average over fixes containing that outcome. Time is in seconds, slots start at one, fractions round up. AUC is mean remaining fraction of runtime at discovery. Curves sample at 5% intervals. `10` and `3s` are unconditional fractions of fixes with a hit in ten emissions or three distinct survivors respectively. Empty inventories count as misses.
* Replay total is serial mutant time plus observed ranking work, excluding generation and baseline setup. The oracle times include process starts, historical tests and applicable regression checks. They hold per-edit times fixed even though killer reuse, cache state and test selection can change with order. Local supplemental times can differ from the reference machine. Use slots alongside seconds. Live total includes preparation and ranking through the last judgment.
* Only strictly earlier committer timestamps within a project supply training labels. Published history keys hash relative edit position, replacement, path and scoped source. Current keys use Leela's fingerprint. History is sparse and may span development branches. Neither regression tests, witness labels, future outcomes nor current execution costs enter the ranking.
* `cheap` uses the branch ranker and its four single-signal ablations. `sparse` sorts ascending by historical covering-test count. `change` prioritizes first edit lines marked by the production diff to the parent, including deletion neighbours. Compound change strategies break ties by sparse, cheap, or cheap without historical rates (`change-boundary`). Adaptive starts cheap and promotes same-file edits within two lines of each verified survivor. Cost estimates operator discoveries per second with one success and five typical durations of smoothing. Learned uses Laplace-smoothed categorical naive Bayes over substitution, binned coverage and change status. Native order breaks ties.
