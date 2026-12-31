"""Single-process pytest entry point. Run only inside a disposable checkout."""

import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import pytest

from pytest_leela.engine import Engine
from pytest_leela.order_hints import mutation_fingerprint

start = time.perf_counter()


def elapsed():
    return time.perf_counter() - start


def run(output, strategy, history, args):
    original = Engine.run
    rows = []
    events = []
    meta = {
        "strategy": strategy,
        "revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
    }

    def schedule(mutants, selectors, coverage):
        meta["setup"] = elapsed()
        for m, ids in zip(mutants, selectors, strict=True):
            p = m.point
            path = Path(p.file_path).resolve().relative_to(Path.cwd())
            fingerprint = mutation_fingerprint(m, path.read_text(), Path.cwd())
            assert fingerprint
            rows.append(
                {
                    "id": fingerprint,
                    "index": m.mutant_id,
                    "file": str(path),
                    "line": p.lineno,
                    "col": p.col_offset,
                    "node": p.node_type,
                    "op": p.original_op + ">" + m.replacement_op,
                    "tests": list(ids),
                    "coverage": len(Engine._covering_tests(m, coverage))
                    if coverage
                    else 0,
                    "seconds": sum(coverage.test_times.get(t, 0) for t in ids)
                    if coverage
                    else 0,
                }
            )
        assert len({r["id"] for r in rows}) == len(rows)
        before = elapsed()
        order = list(range(len(rows)))
        if strategy != "baseline":
            from experiments.ordering.rank import rank

            order = rank(
                rows,
                strategy,
                json.loads(Path(history).read_text()) if history else [],
                meta,
            )
        meta["ordering"] = elapsed() - before
        meta["ready"] = elapsed()
        return order

    def promote(index, remaining):
        from experiments.ordering.rank import adapt

        return adapt(rows, index, remaining)

    def wrapped(self, *a, **kw):
        hints = kw.get("order_hints")
        meta["initial_killer_hints"] = len(hints.entries) if hints is not None else None
        report = kw["on_mutant_timing"]

        def observe(t):
            events.append(
                {
                    "index": t.mutant.mutant_id,
                    "end": elapsed(),
                    "duration": t.wall_time_seconds,
                    "verdict": "timeout" if t.timed_out else t.status,
                    "error": t.error,
                }
            )
            report(t)

        kw.update(
            schedule=schedule,
            on_mutant_timing=observe,
            promote=promote if strategy == "adaptive" else None,
        )
        result = original(self, *a, **kw)
        meta["pruned"] = result.mutants_pruned
        return result

    if seed := os.getenv("ORDER_TEST_SEED"):
        meta["test_seed"] = int(seed)
        random.seed(meta["test_seed"])
    Engine.run = wrapped
    try:
        code = pytest.main(args)
    finally:
        Engine.run = original
    meta.update(total=elapsed(), exit=int(code))
    assert rows and sorted(e["index"] for e in events) == [r["index"] for r in rows]
    from experiments.ordering.features import extract

    extract(rows)
    Path(output).write_text(json.dumps({"meta": meta, "rows": rows, "events": events}))
    return code


if __name__ == "__main__":
    sys.exit(run(*sys.argv[1:4], sys.argv[4:]))
