# Predictive mutant ordering experiment

[Balamut suite and reproduction instructions](balamut/README.md)

[Findings](findings.md) · [Curves](curves.svg) · [Tables](tables.md) · [Per-run metrics](data/metrics.csv) · [Traces](data)

The public pytest command line is unchanged. The disposable benchmark process in `capture.py` temporarily wraps Engine.run to supply two optional callbacks. The scheduler sees a frozen inventory, selectors and a private coverage snapshot after the ordinary clean baseline and partition. The engine checks the proposed index permutation, owns the original selectors and executes the original runner. The adaptive callback can permute only the remaining suffix after an observed survival. No changes to generation, test-order optimization, scoring, timeout handling, or ratchet inputs. The normal resource limit still applies. Incomplete inventories fail capture. Scores have no route into verdicts.

## Reproduce

Run in the repository root on Linux with CPython 3.12.14. The replay needs only the standard library. It rewrites derivative files. Ranking time is measured afresh, so tiny differences are expected.

```sh
python -m experiments.ordering.replay
python -m experiments.ordering.report
uv sync --frozen --all-extras
.venv/bin/python -m pytest -q tests/leela/describe_predictive_order.py
.venv/bin/python -m mypy
.venv/bin/python -m pytest -q
```

The raw gzip JSON files are complete runs. `rows` is generation order with selectors, AST and test features, operator, index and mutation fingerprint. `events` is observation order, joined on index. The recorded end is the elapsed wall clock at the timing callback. `meta` includes setup, readiness, ordering, revision, pruning, process outcome and elapsed through pytest return. The clock starts inside the harness before revision lookup and pytest collection, excluding interpreter imports, cloning, post-run export and report generation.

### New measurements

Use trusted upstream checkouts only. This executes third-party tests in subprocesses. Run without provider credentials in the environment. Pins and target paths are in [bench.py](bench.py). The script uses fresh temporary git clones, PYTHONHASHSEED=0, serial pytest, --leela-optimize-order and Leela's standard timeout policy. Use a dedicated virtualenv for the external projects.

```sh
uv venv /tmp/bench --python 3.12.14
uv pip install --python /tmp/bench/bin/python -e . pytest==9.0.3 pytest-describe==3.1.0 text-unidecode==1.3 iniconfig==2.3.1 packaging==26.4 pluggy==1.7.0 pygments==2.21.1
bench() { /tmp/bench/bin/python -m experiments.ordering.bench "$@"; }
for project in python-slugify cachetools inflection; do
  bench "$project" history
  bench "$project" pilot
done
for project in self config; do
  .venv/bin/python -m experiments.ordering.bench "$project" pilot
done
bench python-slugify validate baseline random combined
bench python-slugify validate cheap
bench inflection validate baseline combined
.venv/bin/python -m experiments.ordering.bench cachetools once cheap
python -m experiments.ordering.replay
python -m experiments.ordering.report
```

The original slugify and cachetools pilots used the dev environment plus text-unidecode 1.3. Inflection, prior releases and the matched slugify runs used the minimal environment. Use the same interpreter for both arms for a new comparison. The self cases exercise a pinned target checkout with the experimental engine. Python assertions must be enabled. Each validate call runs twice with strategy order reversed on repeat two. Cold starts with a separate pytest cache for each strategy and repeat. Warm immediately repeats with that same cache. This includes Leela first-killer hints and excludes any verdict reuse. Python bytecode, OS page cache and machine load are uncontrolled. The once mode runs one cold sample per strategy. Historical captures use earlier commits only. The runner expects pytest exit 1 on observed survivors in these fixtures.

To independently check witnesses on a clean checkout at the given project's pilot SHA, run `/tmp/bench/bin/python -m experiments.ordering.witness python-slugify /path/to/python-slugify` and likewise for cachetools and inflection. This extracts git archives, edits source lines directly, and runs ordinary upstream tests and probes in fresh Python processes. No import hook is involved.

### Interpretation

Replay carries each matched baseline interval (including dispatch) to its new position, adds measured ranking work and preserves the startup and reporting tail. Source features are precomputed in replay. Live timing includes their computation for predictive strategies. Replay assumes order-independent outcomes and intervals. Comparisons against the pilot verify fingerprint, generation index, selector multiset, pruned count and reporting status. Selector order differences are recorded separately. Any status or membership difference is written to discrepancies.json and fails replay after export. Replay parity alone is by construction.

New means the exact function-relative fingerprint did not survive in the earlier release. An edit to the enclosing function can invalidate a fingerprint even for a previously seen defect. New is not proof of a new bug. Timeouts and errors are excluded from fitting and discovery. AUC is the mean over survivors of 1 minus discovery time divided by total time, including setup and the final tail. This is the normalized area under a right-continuous recall curve. Percentiles use ceiling ranks. Empty populations have undefined metrics.

Static averages nine proxies including statement nesting, branch count, coverage count, comparison family, assertion and mocking string counts, and changes to enclosing source and selected tests. These approximate observable strength and do not measure branch coverage. History uses exact prior survival (weight three), line proximity and smoothed rates by substitution, enclosing function and AST shape. Combined averages these two scores. Ablations zero one term without retuning. Cheap sorts by exact prior survivor, smoothed substitution rate, boundary flip, then lower coverage, retaining stable ties. Adaptive promotes relatives after verified survivors. Cost divides the combined score by a positive runtime proxy using outer test timings, test count and fixed dispatch. These scores are uncalibrated. Learned uses regularized logistic regression on static features with at least 40 historical labels and five of each class. All strategies share an unchanged candidate inventory. The pilot informed strategy selection and the cheap follow-up, so results are exploratory.

### Optional model runs

Use only approved public code. `ORDER_SEND_CODE=yes` explicitly sends snippets of production code, covering tests and directly detected fixtures to the configured chat endpoint. Consult [llm.py](llm.py) for limits. Context is truncated, indirect fixtures may be missed, and fallback selectors may be broad. IDs on the wire are eight-character fingerprint prefixes checked for within-batch collisions. The first valid numeric score per allowed ID wins. Missing IDs follow scored IDs in generation order for pure model ranking. Hybrid falls back to the combined heuristic for missing scores. Only complete validated score maps are cached by endpoint and exact request. Use a fresh hint directory per cold measurement. Model hints and pytest caches are independent.

Start the optional local server in a separate environment with llama-cpp-python 0.3.38. It constrains the output grammar to the given IDs and 0.1 increments. The actual model is the GGUF passed to the server. Use an accurate model label and change it when replacing weights. This server binds loopback only.

```sh
uv venv /tmp/llmenv --python 3.12.14
uv pip install --python /tmp/llmenv/bin/python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu --only-binary=:all: llama-cpp-python==0.3.38
/tmp/llmenv/bin/python experiments/ordering/local.py /path/to/SmolLM2-135M-Instruct-Q4_K_M.gguf
```

From a second shell in the Leela root, with a clean python-slugify checkout at the pilot revision, run

```sh
export PYTHONPATH="$PWD"
export ORDER_SEND_CODE=yes ORDER_ENDPOINT=http://127.0.0.1:8819/v1/chat/completions
export ORDER_MODEL=smollm2-135m-instruct-q4_k_m ORDER_GROUP=module
export ORDER_CACHE="$(mktemp -d)" ORDER_TIMEOUT=300
export ORDER_INPUT_USD_M=0 ORDER_OUTPUT_USD_M=0
(cd /path/to/python-slugify && /tmp/bench/bin/python -m experiments.ordering.infer python-slugify)
python -m experiments.ordering.replay
python -m experiments.ordering.report
```

For another provider choose an authorized chat-completions URL and model, with ORDER_API_KEY supplied through the environment when needed. Set real input/output prices per million tokens or leave both unset for unknown cost. No keys or endpoints are recorded in results. Group by function, class or module, up to eight candidates per batch. infer runs cold and warm on the already-generated inventory. bench also accepts llm and hybrid as strategies with a configured provider. Prefer separate inference plus replay to avoid exposing credentials to test processes.

### Extended checks and audit

The validation extension included the following runs. These commands add separate traces to the same directory. The first two live repeats used the original source extractor on slugify. Later repeats cache the AST definitions per file and reuse test context across parameters. The scores are unchanged. The second cachetools pair uses the minimal environment, unlike the dev-environment pilot. The test seed controls Python random independently of both hash seed and scheduling seed.

```sh
ORDER_REPEAT_OFFSET=2 bench python-slugify validate baseline cheap combined random
bench python-slugify once history learned learned-cost static adaptive cost
ORDER_TEST_SEED=17 ORDER_REPEAT_OFFSET=1 bench cachetools once cheap baseline
ORDER_TEST_SEED=17 ORDER_REPEAT_OFFSET=2 bench cachetools once cheap baseline
/tmp/bench/bin/python -m experiments.ordering.ttl_check /path/to/cachetools
/tmp/bench/bin/python -m experiments.ordering.random_selection /path/to/cachetools
python -m experiments.ordering.replay
python -m experiments.ordering.compare
python -m experiments.ordering.report
```

The **replay command intentionally exits nonzero on the retained cachetools differences**. Read [the differences](data/discrepancies.json) and [the diagnosis](findings.md), then run compare and report separately. Each discrepancy records pilot and observed generation index, selected node IDs and status. A seeded repeat can differ from the original unseeded pilot. [Paired comparisons](data/paired.csv) compare a strategy to the same repeat and phase, falling back to the pilot if no baseline exists. Deltas subtract the reference. Negative elapsed-time differences and positive AUC differences favor the strategy. The witness columns restrict discovery to IDs with independently demonstrated behavior changes. A blank means no such observation. The exploratory once runs share reference repeat 0 and were collected separately. Do not interpret them as randomized paired trials.

The inference traces include interrupted and failed calls. The Qwen attempt used larger context limits of 2400, 2000 and 600 characters for production, tests and fixtures. The smaller model used 650, 500 and 300. Only the first two SmolLM2 batches returned before the local server was stopped for latency and uniform scores. To reproduce that partial-availability condition stop the server after two responses. Normal use attempts every batch. Model runs that returned no scores are preserved as failure diagnostics and excluded from comparative rankings.

The offline batch study uses a clean pilot checkout per library and makes no network calls. In the Leela root set `export PYTHONPATH="$PWD"`, then use `(cd /path/to/cachetools && /tmp/bench/bin/python -m experiments.ordering.batch_study cachetools)` and the equivalent command for python-slugify and inflection. The outputs count serialized JSON message bytes, not tokens.
