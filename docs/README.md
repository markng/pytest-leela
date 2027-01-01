# Leela documentation

Start with the [project quick start](../README.md#quick-start), then choose a guide:

| Task | Guide |
|---|---|
| Select files, changed lines, resource limits, agent guidance, benchmarks | [Usage](usage.md) |
| Understand verdicts and failure confirmation | [Results](results.md) |
| Generate HTML or consume JSONL, including schema compatibility | [Reports](reports.md) |
| Configure exclusions, operators, error policy and skip pragmas | [Configuration](configuration.md) |
| Cache ordering hints in GitHub/Forgejo Actions and assess risks | [CI and ordering](ci.md) |
| Plan shards, verify receipts, inspect bounded selections | [Sharding](sharding.md) |
| Understand baselines, Django, reloads and legacy Python API semantics | [Execution and API](execution.md) |
| Run offline fixtures and distinguish verified from unmeasured coverage | [Conformance](conformance.md) |

See also the [changelog](../CHANGELOG.md) and [source](../src/pytest_leela/).

## Check documentation and package descriptions locally

From the repository root, in a Python 3.12+ environment:

```bash
python -m pip install -e '.[dev,django]' build twine
python -m pytest tests/test_documentation.py
python -m build
python scripts/check_distribution.py dist/*.whl dist/*.tar.gz
python -m twine check --strict dist/*.whl dist/*.tar.gz
```

The tests execute the README example and validate local links. The distribution
check reads the actual wheel `METADATA` and sdist `PKG-INFO`, verifies the concise
Markdown description, and checks that the sdist contains the linked guides.
These commands build and inspect local artifacts only; they do not publish them.
