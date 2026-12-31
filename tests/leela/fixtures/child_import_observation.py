"""Run from unmodified public cf_subprocess with Python >=3.14 and Leela.

PYTHONPATH must include fixture/src and Leela/src. sitecustomize adds stderr
observations only, not mutant transport. No fixture source/tests are edited.
"""
import hashlib
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import os

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.coverage_tracker import collect_coverage
from pytest_leela.import_hook import install_hook, remove_hook
from pytest_leela.models import Mutant
from pytest_leela.runner import ProjectModuleScope, run_control, run_tests_for_mutant

OBSERVER = '''
import atexit, hashlib, json, pathlib, sys
@atexit.register
def observe():
    m = sys.modules.get("__main__")
    if not str(getattr(m, "__file__", "")).endswith("cf_subprocess/cli.py"):
        return
    p = pathlib.Path(m.__file__).resolve()
    print("CHILD_EVIDENCE=" + json.dumps({
        "file": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        "source_hex": p.read_bytes().hex(), "one": m.describe(["a"]),
        "code": m.describe.__code__.co_code.hex(),
        "constants": repr(m.describe.__code__.co_consts),
        "loader": type(m.__loader__).__name__,
        "mutation_finders": [type(f).__name__ for f in sys.meta_path
                             if type(f).__module__ == "pytest_leela.import_hook"],
    }), file=sys.stderr)
'''


def main():
    path = Path("src/cf_subprocess/cli.py").resolve()
    source = path.read_text()
    point, = [p for p in find_mutation_points(source, str(path), "cf_subprocess.cli")
              if p.original_op == "Gt"]
    mutant = Mutant(point, "GtE", 0)
    sources, files = {"cf_subprocess.cli": source}, {"cf_subprocess.cli": str(path)}
    ids = ["tests/test_cli.py::test_cli_many", "tests/test_cli.py::test_cli_one"]
    records = []
    original_run = subprocess.run

    def recorded_run(*args, **kwargs):
        completed = original_run(*args, **kwargs)
        records.append({"command": args[0], "rc": completed.returncode,
                        "stdout": completed.stdout, "stderr": completed.stderr})
        return completed

    with tempfile.TemporaryDirectory() as observer_dir:
        Path(observer_dir, "sitecustomize.py").write_text(OBSERVER)
        os.environ["PYTHONPATH"] = observer_dir + os.pathsep + os.environ["PYTHONPATH"]
        subprocess.run = recorded_run
        scope = ProjectModuleScope()
        control = run_control(ids, None, frozenset(), scope)
        assert control.error() is None and not control.failures()
        baseline = records[:]
        records.clear()
        coverage = collect_coverage([str(path)], "tests", test_node_ids=ids)
        coverage_at_mutation = sorted(coverage.tests_for(str(path), point.lineno))
        records.clear()
        result = run_tests_for_mutant(mutant, sources, files, test_ids=ids, scope=scope)
        mutant_children = records[:]
        sys.modules.pop("cf_subprocess.cli", None)
        finder = install_hook(sources, mutant, files)
        try:
            parent = importlib.import_module("cf_subprocess.cli")
            parent_evidence = {"file": parent.__file__, "one": parent.describe(["a"]),
                               "code": parent.describe.__code__.co_code.hex(),
                               "constants": repr(parent.describe.__code__.co_consts),
                               "loader": type(parent.__loader__).__name__}
        finally:
            remove_hook(finder)
    evidence = {"python": sys.version, "source_hex": path.read_bytes().hex(),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "baseline": baseline, "parent_mutant": parent_evidence,
                "mutant_children": mutant_children,
                "coverage_at_mutation": coverage_at_mutation,
                "result": {"status": result.status, "tests_run": result.tests_run,
                           "error": result.error, "verified_killing_test": result.verified_killing_test}}
    assert parent_evidence["one"] == "many"
    assert result.status == "error" and not coverage_at_mutation
    assert result.error.startswith("child mutation visibility unverified:")
    assert result.tests_run == 2 and result.verified_killing_test is None
    assert len(baseline) == len(mutant_children) == 2
    for before, after in zip(baseline, mutant_children, strict=True):
        assert before == after
        child = json.loads(after["stderr"].removeprefix("CHILD_EVIDENCE="))
        assert child["source_hex"] == evidence["source_hex"]
        assert child["sha256"] == evidence["sha256"]
        assert child["file"] == parent_evidence["file"]
        assert child["code"] != parent_evidence["code"]
        assert child["one"] == "one" and child["mutation_finders"] == []
    evidence["child_execution"] = "unsupported/unobserved"
    print("EVIDENCE=" + json.dumps(evidence, sort_keys=True))


if __name__ == "__main__":
    main()
