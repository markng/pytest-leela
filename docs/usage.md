# Choosing targets and running Leela

[Documentation index](README.md) · [Project overview](../README.md)

When no `--target` is given, pytest-leela auto-discovers source files:

1. Looks for a `target/` or `src/` directory (in that order) and mutates all `.py` files inside it
2. If neither exists, falls back to the project root (skipping `.venv`, `build`, `dist`, `__pycache__`, `node_modules`, `.git`, and similar non-source directories)

Test files (`test_*.py`, `*_test.py`, `conftest.py`, `tests.py`) are always excluded from mutation.

Exclude patterns from `[tool.pytest-leela]` (see [Configuration](configuration.md)) are applied
after target discovery, so you can auto-discover `src/` while still excluding specific paths.

**Target specific modules (pass `--target` multiple times):**

```bash
pytest --leela --target myapp/models.py --target myapp/views.py
```

**Only mutate lines changed vs a branch:**

```bash
pytest --leela --diff main
```

**Limit CPU cores:**

```bash
pytest --leela --max-cores 4
```

**Cap memory usage:**

```bash
pytest --leela --max-memory 4096
```

**Combine flags:**

```bash
pytest --leela --diff main --max-cores 4 --max-memory 4096
```

## Agent guidance

Print compact agent guidance for writing good mutation tests, without running tests:

```bash
pytest --noconftest --skill > SKILL.md
```

Leela skips test collection, but pytest can import `conftest.py` before Leela
prints the skill. Use `--noconftest` when exporting the Markdown from a project
so its conftest files cannot add output or prevent the export.

## Benchmarking

```bash
pytest --leela-benchmark
```
