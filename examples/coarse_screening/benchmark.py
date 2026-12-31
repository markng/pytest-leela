"""Cold-process synthetic comparison; run with the project's installed Python.

    python examples/coarse_screening/benchmark.py --output /tmp/coarse-results.json

Each row runs the real Engine and pytest runner, with the same test selection
and both structural probes enabled. No timing claims follow from one sample.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CASES = {
    "well_covered": (
        "def f(a: int, b: int) -> int:\n    x = a * b + a\n    return x or 42\n",
        "assert f(2, 3) == 8\n        assert f(4, 2) == 12\n        assert f(0, 0) == 42",
    ),
    "poorly_covered": (
        "def f(a: int, b: int) -> int:\n    x = a * b + a\n    return x or 42\n",
        "assert f(0, 0) == 42",
    ),
    "counterexample": (
        "def f() -> int:\n    x = 1 * 0\n    return 42\n",
        "assert f() == 42",
    ),
}


def worker(case: str, mode: str, output: Path) -> None:
    from pytest_leela.coarse import is_coarse
    from pytest_leela.engine import Engine

    source, assertion = CASES[case]
    with tempfile.TemporaryDirectory(prefix="leela-coarse-case-") as directory:
        root = Path(directory)
        os.chdir(root)
        sys.path.insert(0, directory)
        (root / "subject.py").write_text(source)
        (root / "describe_subject.py").write_text(
            "from subject import f\n\ndef describe_subject():\n    def it_checks():\n        "
            + assertion + "\n"
        )
        timings = []
        result = Engine(use_coverage=False, coarse_mode=mode).run(
            [str(root / "subject.py")], test_dir=str(root / "describe_subject.py"),
            on_mutant_timing=timings.append,
        )
        output.write_text(json.dumps({
            "case": case, "mode": mode, "wall_seconds": result.wall_time_seconds,
            "coarse_executed": sum(is_coarse(r.mutant) for r in result.results),
            "fine_executed": sum(not is_coarse(r.mutant) for r in result.results),
            "deferred": len(result.deferred), "complete": result.complete,
            "killed": result.killed, "survived": len(result.survived),
            "errors": len(result.errors),
            "outcomes": [
                {"id": r.mutant.mutant_id, "coarse": is_coarse(r.mutant),
                 "line": r.mutant.point.lineno, "replacement": r.mutant.replacement_op,
                 "status": r.status}
                for r in result.results
            ],
            "deferred_ids": [m.mutant_id for m in result.deferred],
        }, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--mode", choices=("off", "exhaustive", "screen"))
    args = parser.parse_args()
    if args.case is not None:
        worker(args.case, args.mode, args.output.resolve())
        return
    script = Path(__file__).resolve()
    rows = []
    with tempfile.TemporaryDirectory(prefix="leela-coarse-benchmark-") as directory:
        for case in CASES:
            for mode in ("off", "exhaustive", "screen"):
                output = Path(directory) / f"{case}-{mode}.json"
                subprocess.run(
                    [sys.executable, str(script), "--case", case, "--mode", mode,
                     "--output", str(output)], check=True,
                )
                rows.append(json.loads(output.read_text()))
    args.output.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
