"""Check variation in coverage of RRCache.__delitem__ with no mutation."""

import json
import random
import subprocess
import sys
import unittest
from pathlib import Path

from .bench import DATA, PROJECTS


def measure(checkout):
    root = Path(checkout).resolve()
    assert (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True
        ).strip()
        == PROJECTS["cachetools"][2]
    )
    sys.path[:0] = [str(root / "src"), str(root)]
    from cachetools import RRCache
    from tests.test_rr import RRCacheTest

    target = RRCache.__delitem__.__code__
    assert Path(target.co_filename).resolve() == root / "src/cachetools/__init__.py"
    report = {}
    for seed in (0, 1, 2, 3, 17, 17):
        random.seed(seed)
        selected = set()

        def trace(frame, event, arg, selected=selected):
            if frame.f_code is target and event == "line" and frame.f_lineno == 309:
                selected.add(active)  # noqa: B023 - synchronous test trace
            return trace

        for test in unittest.defaultTestLoader.loadTestsFromTestCase(RRCacheTest):
            active = test.id()
            sys.settrace(trace)
            try:
                result = test.run()
            finally:
                sys.settrace(None)
            assert result.wasSuccessful()
        assert report.setdefault(seed, sorted(selected)) == sorted(selected)
    (DATA / "rr-coverage.txt").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    measure(sys.argv[1])
