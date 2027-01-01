"""Run fresh matched oracle arms on selected current edits."""

import json
import sys
import tempfile
import time
from pathlib import Path

from pymutbench import validate
from pymutbench.artifacts import edit_lines, read_jsonl
from pymutbench.oracle import Oracle
from pymutbench.scope import changed_lines
from pymutbench.subjects import SUBJECTS

from .corpus import DATA, read


def trial(directory, repo, inputs, strategy):
    subject = directory.parent.name
    scope = json.loads((directory / "scope.json").read_text())
    bug = json.loads((directory / "bug.json").read_text())
    files = json.loads((directory / "fix.json").read_text())["files"]
    arts = {a.aid: a for a in read_jsonl(directory / "union.jsonl")}
    meta, *results = read(directory / "oracle.jsonl")
    recorded = {v["aid"]: v for v in results if "aid" in v}
    with tempfile.TemporaryDirectory() as tmp:
        started = time.perf_counter()
        oracle = Oracle(repo, Path(tmp), SUBJECTS[subject], bug, jobs=1)
        try:
            info = oracle.prepare(sorted(scope))
            assert not info["baseline_red"] and not info["t_fix_dropped"]
            assert info["expected_tests"] == meta["expected_tests"]
            prepared = time.perf_counter()

            def key(row):
                art = arts[row[2]]
                first, last = edit_lines(oracle.originals[art.path], art.edit)
                return (
                    first not in changed_lines(files[art.path]["diff_u0"]),
                    len(oracle.covering(art.path, first, last)),
                )

            order = sorted(inputs, key=key) if strategy == "change-sparse" else inputs
            ranked = time.perf_counter()
            events = []
            for idx, _, aid, _ in order:
                result = oracle.judge(arts[aid])
                events.append(
                    dict(
                        index=int(idx),
                        elapsed=time.perf_counter() - started,
                        recorded=recorded[aid]["status"],
                        **result,
                    )
                )
            return {
                "strategy": strategy,
                "tests": info["expected_tests"],
                "setup": prepared - started,
                "ranking": ranked - prepared,
                "total": time.perf_counter() - started,
                "events": events,
            }
        finally:
            oracle.close()


if __name__ == "__main__":
    root, generated, python, *pairs = sys.argv[1:]
    validate.VENV_PYTHON = python
    for n, pair in enumerate(pairs):
        name, repo = pair.split("=")
        directory = Path(root).joinpath(*name.split("@"))
        inputs = sorted(
            json.loads((Path(generated) / (name + ".json")).read_text())["rows"],
            key=lambda r: int(r[0]),
        )
        assert inputs
        for strategy in ["baseline", "change-sparse"][:: (-1) ** (n % 2)]:
            result = trial(directory, Path(repo), inputs, strategy)
            dest = DATA / "live"
            dest.mkdir(parents=True, exist_ok=True)
            (dest / (name + "-" + strategy + ".json")).write_text(
                json.dumps(result, indent=2) + "\n"
            )
            print(
                name,
                strategy,
                result["total"],
                [e["status"] for e in result["events"]],
                flush=True,
            )
