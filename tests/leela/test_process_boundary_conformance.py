"""Independent stdlib-only reductions; no copied external fixtures.

Characterize the in-process runner, not hypothetical subprocess isolation.
Watchdog expiry is a failure, never an oracle timeout verdict.
"""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


def describe_process_boundary_oracle():
    @pytest.mark.parametrize(
        "mode", ["disk_import", "checked_child", "ignored_child", "exit_zero", "exit_nonzero"],
    )
    def it_distinguishes_process_execution_from_a_verdict(tmp_path, mode):
        (tmp_path / "pytest.ini").write_text("[pytest]\n")
        source = "def value():\n    return 1 + 2\n"
        target = tmp_path / "boundary_subject.py"
        target.write_text(source)
        actions = {
            "disk_import": '''
    child = subprocess.run([sys.executable, "-c",
        "import boundary_subject; print(boundary_subject.value())"],
        capture_output=True, text=True, check=True)
    Path("child.json").write_text(json.dumps({"stdout": child.stdout, "rc": child.returncode}))
    assert child.stdout == "3\\n"
''',
            "checked_child": '''
    child = subprocess.run([sys.executable, "-c", "import sys; sys.exit(int(sys.argv[1]) != 3)", str(actual)])
    Path("child.json").write_text(json.dumps({"rc": child.returncode}))
    assert child.returncode == 0
''',
            "ignored_child": '''
    child = subprocess.run([sys.executable, "-c", "import sys; sys.exit(int(sys.argv[1]) != 3)", str(actual)])
    Path("child.json").write_text(json.dumps({"rc": child.returncode}))
''',
            "exit_zero": "\n    if actual != 3: os._exit(0)\n",
            "exit_nonzero": "\n    if actual != 3: os._exit(23)\n",
        }
        (tmp_path / "test_boundary.py").write_text('''
import json, os, subprocess, sys
from pathlib import Path
import boundary_subject

def describe_value():
    def it_checks_value():
        actual = boundary_subject.value()
        with Path("observed.jsonl").open("a") as stream:
            stream.write(json.dumps(actual) + "\\n")
''' + '\n'.join('    ' + line for line in actions[mode].splitlines()))
        # Hard exits must never terminate the suite itself.
        probe = '''
import json
from pathlib import Path
from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.runner import ProjectModuleScope, run_control, run_tests_for_mutant
path = Path("boundary_subject.py").resolve()
source = path.read_text()
point, = [p for p in find_mutation_points(source, str(path), "boundary_subject") if p.original_op == "Add"]
ids = ["test_boundary.py::describe_value::it_checks_value"]
scope = ProjectModuleScope()
control = run_control(ids, None, frozenset(), scope)
assert control.error() is None and not control.failures()
assert control.collector.total == 1
Path("baseline.json").write_text(json.dumps({"passed": True, "tests_run": 1}))
result = run_tests_for_mutant(Mutant(point, "Sub", 701),
    {"boundary_subject": source}, {"boundary_subject": str(path)},
    test_ids=ids, test_times={ids[0]: 0.01}, scope=scope)
Path("result.json").write_text(json.dumps({
    "status": result.status, "error": result.error,
    "tests_run": result.tests_run, "killing_test": result.killing_test,
    "verified_killing_test": result.verified_killing_test,
}))
'''
        env = dict(
            os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1",
            PYTEST_PLUGINS="pytest_describe.plugin",
            PYTHONPATH=os.pathsep.join([
                str(tmp_path), str(Path(__file__).resolve().parents[2] / "src"),
            ]),
        )
        completed = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path,
                                   env=env, capture_output=True, text=True, timeout=15)
        (tmp_path / "worker.json").write_text(json.dumps({
            "mode": mode, "returncode": completed.returncode,
            "stdout": completed.stdout, "stderr": completed.stderr,
        }))
        assert completed.returncode == (23 if mode == "exit_nonzero" else 0), completed.stdout + completed.stderr
        assert json.loads((tmp_path / "baseline.json").read_text()) == {"passed": True, "tests_run": 1}
        # Closed before hard exit: proves the mutant body ran even without a result.
        observed = (tmp_path / "observed.jsonl").read_text().splitlines()
        assert [json.loads(row) for row in observed] == [3, -1]
        assert target.read_text() == source
        if mode.startswith("exit_"):
            # Even exit(0) is NOT a survivor: there is no completed oracle result.
            assert not (tmp_path / "result.json").exists()
            return
        killed = mode == "checked_child"
        test_id = "test_boundary.py::describe_value::it_checks_value" if killed else None
        result = json.loads((tmp_path / "result.json").read_text())
        error = result["error"]
        assert (error is None) == killed
        if not killed:
            assert error.startswith("child mutation visibility unverified:")
        assert result == {
            "status": "killed" if killed else "error", "error": error,
            "tests_run": 1, "killing_test": test_id, "verified_killing_test": test_id,
        }
        child = json.loads((tmp_path / "child.json").read_text())
        assert child == ({"stdout": "3\n", "rc": 0} if mode == "disk_import" else {"rc": 1})
