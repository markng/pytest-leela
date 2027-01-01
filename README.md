# pytest-leela

**Find gaps in your tests with type-aware mutation testing for Python.**

[![PyPI version](https://img.shields.io/pypi/v/pytest-leela)](https://pypi.org/project/pytest-leela/)

Leela makes small changes to your code (such as replacing `+` with `-`) and runs
covering pytest tests to see whether they notice. A surviving mutation points to
behavior your tests may not check. Type annotations prune unsuitable mutations;
per-test coverage keeps each mutation's test selection focused.

## Install

Requires **Python 3.12+** and **pytest 7.0+**. In your project's Python environment:

```bash
python -m pip install pytest-leela
```

## Quick start

In an empty directory, save these two files.

**`calculator.py`**

```python
def add(a: int, b: int) -> int:
    return a + b
```

**`test_calculator.py`**

```python
from calculator import add


def test_add():
    assert add(2, 3) == 5
```

Run the ordinary tests first, then mutate the source file:

```bash
python -m pytest -q
python -m pytest --leela --target calculator.py
```

For an existing project, run from its root with the tests and dependencies
installed. Use `--target` for an explicit source file or directory (repeat it for
multiple targets). Without it, Leela discovers `target/`, then `src/`, then the
project root; test files are excluded. See [target selection](docs/usage.md).

## Read the results

After the ordinary tests pass, Leela checks a clean baseline, reports progress
for each mutant, and prints a summary. It does not edit your source files.

| Verdict | Meaning |
|---|---|
| **killed** | A test caught the mutation, or a non-call-phase failure was causally confirmed. |
| **survived** | Tests passed with no observed child launch. Inspect the behavior and add a meaningful assertion if it should matter. |
| **timeout** | A runner deadline, not evidence of an assertion kill. |
| **error** | No trustworthy verdict was obtained, including passing tests with unverified child mutation visibility. |

The displayed score is **killed / (killed + survived)**; timeouts and errors are
excluded. A high score is not proof of correctness. Surviving mutants fail the
session; errors do too by default. Check pytest's exit status, not just the score.
If the clean baseline fails, Leela aborts without scoring mutants.
[Full verdict details](docs/results.md) explain confirmation rules and the
historical Python API's different timeout accounting.

Add `--leela-html report.html` to the mutation command, then open the
self-contained report in a browser to inspect survivors interactively.

## Next steps

- [Usage](docs/usage.md): targets, diff mode, resource limits, agent guidance and benchmarks.
- [Configuration](docs/configuration.md): operators, exclusions, skip pragmas and error policy.
- [Reports](docs/reports.md): HTML navigation, timings and JSONL schemas.
- [CI and ordering](docs/ci.md): experimental ordering, safety caveats and cache recipes.
- [Experimental sharding](docs/sharding.md): plans, workers, receipts and selection traces.
- [Execution and API](docs/execution.md): baselines, Django, reloads and legacy semantics.
- [Documentation index](docs/README.md) · [Changelog](CHANGELOG.md) · [Issues](https://github.com/markng/pytest-leela/issues)

Leela runs mutants serially via import hooks. Registered Django model and
admin targets use fresh interpreters; other targets run in-process.
`--max-cores` limits CPU
affinity where supported; it is not a mutant worker count. Read the execution
and CI guides before integrating framework-heavy or order-sensitive suites.

## License

[MIT](LICENSE)

### Concurrency reporting

The terminal summary separates Leela mutation parallelism from observed pytest
workers and from configuration (`--max-cores` and the outer pytest `-n`).
Leela still dispatches mutation attempts serially. Official pytest protocol hooks
observe in-process mutation workers; official xdist node-ready/node-down hooks
observe the peak number of live, ready xdist workers (not simultaneous test
bodies). Requested `-n` values are never evidence of workers starting.

Baseline sessions are excluded. No observed work reports **0**; an observed
in-process protocol reports **1**. Neither proves the absence of nested workers:
nested sessions that do not load the probe cannot be observed, so their
concurrency is explicitly **unknown**, even when a supported worker was seen.
Third-party dispatch hooks also make the overall observation **unknown**.
This does not measure CPU usage or concurrency inside a test (threads,
subprocesses, async tasks). Reporting uses hooks only, never replaces
`pytest.main()`, and does not change execution, defaults, or JSONL events.

## Experimental local watcher and MCP

Run `pytest --leela-watch --target src` to watch for edits on Linux or macOS.
See [local watch](docs/watch.md) for the module entry point and limitations.
The optional [read-only MCP server](docs/mcp.md) reads watcher results over
stdio. Both commands require explicit opt-in.
