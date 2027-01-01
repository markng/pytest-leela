"""Rejudge edits that the historical union gated out, with the new Leela origin."""

import json
import sys
import tempfile
from pathlib import Path

from pymutbench import validate
from pymutbench.artifacts import artifact_id, read_jsonl
from pymutbench.oracle import Oracle
from pymutbench.subjects import SUBJECTS

from .corpus import DATA, TOOL, read


def fill(root, generated, subjects):
    dest = DATA / "supplement"
    dest.mkdir(parents=True, exist_ok=True)
    for path in sorted(generated.glob("*.json")):
        output = dest / path.name
        if output.exists():
            continue
        project, commit = path.stem.split("@")
        directory = root / project / commit
        inputs = json.loads(path.read_text())["rows"]
        meta, *rows = read(directory / "oracle.jsonl")
        gated = {v["aid"] for v in rows if v.get("status") == "gated_out"}
        pending = [r for r in inputs if r[2] in gated]
        if not pending:
            continue
        print(path.stem, len(pending), flush=True)
        repo = subjects / project
        validate.VENV_PYTHON = str(subjects / (project + ".venv") / "bin/python")
        if not repo.exists() or not Path(validate.VENV_PYTHON).exists():
            continue
        bug = json.loads((directory / "bug.json").read_text())
        scope = json.loads((directory / "scope.json").read_text())
        arts = {a.aid: a for a in read_jsonl(directory / "union.jsonl")}
        for idx, op, aid, _ in pending:
            arts[aid].origins.append({"tool": TOOL, "operator": op, "native_id": idx})

        def judge(
            ids, repo=repo, project=project, bug=bug, scope=scope, meta=meta, arts=arts
        ):
            with tempfile.TemporaryDirectory() as tmp:
                oracle = Oracle(repo, Path(tmp), SUBJECTS[project], bug, jobs=1)
                try:
                    # Keep the benchmark's exact baseline exclusions even if
                    # an environment-sensitive test passes on this machine.
                    oracle.excluded = sorted(
                        set(oracle.excluded) | set(meta["baseline_red"])
                    )
                    info = oracle.prepare(sorted(scope))
                    assert not info["baseline_red"], info["baseline_red"]
                    for key in (
                        "expected_tests",
                        "t_fix",
                        "t_fix_dropped",
                    ):
                        assert info[key] == meta[key], (key, info[key], meta[key])
                    results = []
                    for aid in ids:
                        art = arts[aid]
                        assert (
                            artifact_id(art.path, art.apply(oracle.originals[art.path]))
                            == aid
                        )
                        results.append(oracle.judge(art))
                    return results
                finally:
                    oracle.close()

        try:
            first = judge(dict.fromkeys(r[2] for r in pending))
            second = (
                judge([r["aid"] for r in first if r.get("witness")])
                if any(r.get("witness") for r in first)
                else []
            )
            output.write_text(
                json.dumps(
                    {"tests": meta["expected_tests"], "first": first, "second": second},
                    indent=2,
                )
                + "\n"
            )
        except (AssertionError, RuntimeError) as exc:
            print(path.stem, exc, flush=True)


if __name__ == "__main__":
    fill(*map(Path, sys.argv[1:]))
