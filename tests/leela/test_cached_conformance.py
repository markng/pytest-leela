"""Independent stdlib-only cache oracle; no external fixture or corpus code."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("cached", ["target", "caller", "both"])
@pytest.mark.parametrize("snapshot", [False, True], ids=["scan", "snapshot"])
def test_warm_lru_cache_does_not_hide_mutant(tmp_path, cached, snapshot):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    decorator = "@lru_cache(maxsize=None)\n"
    source = (
        "from functools import lru_cache\n"
        + (decorator if cached in {"target", "both"} else "")
        + "def value(number):\n    return number + 2\n"
    )
    target = tmp_path / "cached_subject.py"
    target.write_text(source)
    (tmp_path / "cached_caller.py").write_text(
        "from functools import lru_cache\n"
        "from cached_subject import value\n"
        + (decorator if cached in {"caller", "both"} else "")
        + "def answer(number):\n    return value(number)\n"
    )
    (tmp_path / "test_cached.py").write_text('''
import json
from pathlib import Path
from cached_caller import answer
from cached_subject import value

def test_answer():
    functions = [f for f in (value, answer) if hasattr(f, "cache_info")]
    before = [list(f.cache_info()) for f in functions]
    first, second = answer(1), answer(1)
    after = [list(f.cache_info()) for f in functions]
    with Path("observed.jsonl").open("a") as stream:
        stream.write(json.dumps({"values": [first, second], "before": before,
                                 "after": after}) + "\\n")
    assert first == second == 3
''')
    # All three runs share ONE interpreter, isolated only from the outer suite.
    # Warm the test's exact references before the optional module snapshot.
    probe = '''
import json
from pathlib import Path
import test_cached
from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.runner import (ProjectModuleScope, precompute_user_modules,
                                run_baseline, run_control, run_tests_for_mutant)
assert test_cached.answer(1) == test_cached.answer(1) == 3
functions = [f for f in (test_cached.value, test_cached.answer) if hasattr(f, "cache_info")]
assert all(f.cache_info().currsize == 1 for f in functions)
assert any(f.cache_info().hits > 0 for f in functions)
scope = ProjectModuleScope()
known = precompute_user_modules(scope) if SNAPSHOT else None
if known is not None:
    assert {"cached_subject", "cached_caller", "test_cached"} <= known
ids = ["test_cached.py::test_answer"]
baseline = run_baseline(ids, None, known, scope)
assert baseline.error() is None and not baseline.failures()
assert baseline.collector.total == 1
path = Path("cached_subject.py").resolve()
source = path.read_text()
point, = [p for p in find_mutation_points(source, str(path), "cached_subject")
          if p.original_op == "Add"]
result = run_tests_for_mutant(Mutant(point, "Sub", 811),
    {"cached_subject": source}, {"cached_subject": str(path)},
    test_ids=ids, test_times={ids[0]: 0.01}, scope=scope,
    known_user_modules=known)
control = run_control(ids, None, known, scope)
assert control.error() is None and not control.failures()
assert control.collector.total == 1
Path("result.json").write_text(json.dumps({
    "status": result.status, "error": result.error,
    "tests_run": result.tests_run, "killing_test": result.killing_test,
    "verified_killing_test": result.verified_killing_test,
}))
'''.replace("SNAPSHOT", repr(snapshot))
    env = dict(
        os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=os.pathsep.join([
            str(tmp_path), str(Path(__file__).resolve().parents[2] / "src"),
        ]),
    )
    completed = subprocess.run(
        [sys.executable, "-c", probe], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=20,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    rows = [json.loads(row) for row in (tmp_path / "observed.jsonl").read_text().splitlines()]
    assert [row["values"] for row in rows] == [[3, 3], [-1, -1], [3, 3]]
    for row in rows:
        assert row["before"] == [[0, 0, None, 0]] * (2 if cached == "both" else 1)
        # The outer cache hits once; with two layers, the inner is called once.
        expected = (
            [[0, 1, None, 1], [1, 1, None, 1]]
            if cached == "both" else [[1, 1, None, 1]]
        )
        assert row["after"] == expected
    assert json.loads((tmp_path / "result.json").read_text()) == {
        "status": "killed", "error": None, "tests_run": 1,
        "killing_test": "test_cached.py::test_answer",
        "verified_killing_test": "test_cached.py::test_answer",
    }
    assert target.read_text() == source
