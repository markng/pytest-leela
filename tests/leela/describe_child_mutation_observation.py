"""Passing child assertions do not prove execution of the parent's mutant.

A cooperating child can explicitly install the existing hook. This is not
propagation or a new runner mode. Unverified passing runs are not scored.
"""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


SOURCE = "def value():\n    return 1 + 2\n"
SETUP = '''
from pathlib import Path
from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.import_hook import install_hook
from pytest_leela.models import Mutant
path = Path("boundary_subject.py").resolve()
source = path.read_text()
point, = [p for p in find_mutation_points(source, str(path), "boundary_subject") if p.original_op == "Add"]
mutant = Mutant(point, "Sub", 701)
'''
INSTALL = 'install_hook({"boundary_subject": source}, mutant, {"boundary_subject": str(path)})\n'
OBSERVE = '''
import hashlib, json
from pathlib import Path
import boundary_subject as subject
observation = {
    "value": subject.value(),
    "file": str(Path(subject.__file__).resolve()),
    "disk_sha256": hashlib.sha256(Path(subject.__file__).read_bytes()).hexdigest(),
    "code": [subject.value.__code__.co_code.hex(), repr(subject.value.__code__.co_consts)],
    "loader": type(subject.__loader__).__name__,
}
'''


def describe_child_mutation_observation():
    @pytest.mark.parametrize("child_hook", [False, True], ids=["disk", "cooperating"])
    @pytest.mark.parametrize("timed", [False, True], ids=["untimed", "deadline-enabled"])
    def it_distinguishes_baseline_child_execution(tmp_path, child_hook, timed):
        (tmp_path / "pytest.ini").write_text("[pytest]\n")
        target = tmp_path / "boundary_subject.py"
        target.write_text(SOURCE)
        child = OBSERVE + 'print(json.dumps(observation))\n'
        (tmp_path / "test_boundary.py").write_text('''
import json, subprocess, sys
from pathlib import Path


def describe_boundary():
    def it_checks_the_child():
        namespace = {}
        exec(OBSERVE, namespace)
        parent = namespace["observation"]
        prefix = SETUP + INSTALL if COOPERATING and parent["value"] != 3 else ""
        completed = subprocess.run([sys.executable, "-c", prefix + CHILD],
                                   capture_output=True, text=True, check=True, timeout=5)
        child = json.loads(completed.stdout)
        with Path("observed.jsonl").open("a") as stream:
            stream.write(json.dumps({"parent": parent, "child": child}) + "\\n")
        assert child["value"] == 3
''' + f'\nCHILD = {child!r}\nSETUP = {SETUP!r}\nINSTALL = {INSTALL!r}\n'
            + f'OBSERVE = {OBSERVE!r}\nCOOPERATING = {child_hook!r}\n')
        probe = SETUP + f'''
from pytest_leela.runner import ProjectModuleScope, run_control, run_tests_for_mutant
import json
ids = ["test_boundary.py::describe_boundary::it_checks_the_child"]
scope = ProjectModuleScope()
control = run_control(ids, None, frozenset(), scope)
assert control.error() is None and not control.failures()
assert control.collector.total == 1
result = run_tests_for_mutant(mutant,
    {{"boundary_subject": source}}, {{"boundary_subject": str(path)}},
    test_ids=ids, test_times={{ids[0]: 0.01}} if {timed!r} else None, scope=scope)
Path("result.json").write_text(json.dumps({{
    "status": result.status, "error": result.error, "tests_run": result.tests_run,
    "killing_test": result.killing_test, "verified_killing_test": result.verified_killing_test,
}}))
'''
        env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONDONTWRITEBYTECODE="1",
                   PYTEST_PLUGINS="pytest_describe.plugin",
                   PYTHONPATH=os.pathsep.join([str(tmp_path), str(Path(__file__).resolve().parents[2] / "src")]))
        # Watchdog expiry is a harness failure, never an oracle timeout verdict.
        completed = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path,
                                   env=env, capture_output=True, text=True, timeout=20)
        assert completed.returncode == 0, completed.stdout + completed.stderr
        baseline, mutant = [json.loads(row) for row in (tmp_path / "observed.jsonl").read_text().splitlines()]
        assert baseline["parent"]["value"] == baseline["child"]["value"] == 3
        assert mutant["parent"]["value"] == -1
        assert mutant["child"]["value"] == (-1 if child_hook else 3)
        for row in (baseline, mutant):
            for execution in row.values():
                assert execution["file"] == str(target)
                assert execution["disk_sha256"] == baseline["parent"]["disk_sha256"]
        assert baseline["child"]["code"] == baseline["parent"]["code"]
        assert mutant["parent"]["code"] != baseline["parent"]["code"]
        assert (mutant["child"]["code"] == mutant["parent"]["code"]) == child_hook
        assert baseline["child"]["loader"] == "SourceFileLoader"
        assert mutant["child"]["loader"] == (mutant["parent"]["loader"] if child_hook else "SourceFileLoader")
        # Keep the existing schema, but do not mistake unverified execution
        # for survival. A cooperating child's assertion still proves a kill.
        child_execution = ("observed" if mutant["child"]["code"] == mutant["parent"]["code"]
                           else "unsupported/unobserved")
        assert child_execution == ("observed" if child_hook else "unsupported/unobserved")
        test_id = "test_boundary.py::describe_boundary::it_checks_the_child" if child_hook else None
        result = json.loads((tmp_path / "result.json").read_text())
        error = result["error"]
        assert (error is None) == child_hook
        if not child_hook:
            assert error.startswith("child mutation visibility unverified:")
        assert result == {
            "status": "killed" if child_hook else "error", "error": error,
            "tests_run": 1, "killing_test": test_id, "verified_killing_test": test_id,
        }
        assert target.read_text() == SOURCE

        # Independent cold-source oracle: no Leela hook, no changed assertions,
        # and a separate import path. Baseline -> mutant -> restoration twice.
        cold = tmp_path / "cold"
        cold.mkdir()
        cold_target = cold / target.name
        cold_env = dict(env, PYTHONPATH=str(cold))
        for _ in range(2):
            for source, value in [(SOURCE, 3), (SOURCE.replace("+", "-"), -1), (SOURCE, 3)]:
                cold_target.write_text(source)
                command = OBSERVE + '\nprint(json.dumps(observation), flush=True)\nassert subject.value() == 3\n'
                completed = subprocess.run([sys.executable, "-c", command], cwd=cold,
                                           env=cold_env, capture_output=True, text=True, timeout=5)
                evidence = json.loads(completed.stdout)
                assert evidence["file"] == str(cold_target)
                assert evidence["value"] == value
                assert evidence["loader"] == "SourceFileLoader"
                assert evidence["code"] == (baseline if value == 3 else mutant)["parent"]["code"]
                assert evidence["disk_sha256"] == hashlib.sha256(source.encode()).hexdigest()
                assert completed.returncode == (0 if value == 3 else 1)
                if value != 3:
                    assert "AssertionError" in completed.stderr
        assert target.read_text() == SOURCE
