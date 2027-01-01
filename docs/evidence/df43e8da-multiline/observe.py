"""Observation only: run the real serial plugin, logging its runner boundary."""
import ast
import dataclasses
import importlib.metadata
import json
from pathlib import Path
import sys

import pytest
from pytest_leela import engine
from pytest_leela.import_hook import apply_mutation

out = Path(sys.argv[1]).resolve()
observations = {"python": sys.version, "versions": {name: importlib.metadata.version(name) for name in
                           ("pytest-leela", "pytest", "pytest-describe")},
                "collection": [], "selections": [], "results": []}
original_select = engine.Engine._tests_for
original_run = engine.run_tests_for_mutant


def select(mutant, coverage, nodeids):
    selected = original_select(mutant, coverage, nodeids)
    observations["selections"].append({
        "mutant": dataclasses.asdict(mutant), "selected": selected,
        "coverage": {str(line): sorted(tests) for (path, line), tests in coverage.line_to_tests.items() if path == mutant.point.file_path},
        "mutation_source": ast.unparse(apply_mutation(Path(mutant.point.file_path).read_text(), mutant)[0]) + "\n",
        "covering": sorted(coverage.tests_for(mutant.point.file_path, mutant.point.lineno))
        if coverage is not None else None})
    return selected


def run(*args, **kwargs):
    result = original_run(*args, **kwargs)
    observations["results"].append(dataclasses.asdict(result) | {"status": result.status})
    return result


class Observe:
    def pytest_collection_finish(self, session):
        observations["collection"].append([item.nodeid for item in session.items])


engine.Engine._tests_for = staticmethod(select)
engine.run_tests_for_mutant = run
try:
    status = pytest.main(["-q", "--leela", "--target=calc.py",
                          "--leela-jsonl=events.jsonl", *sys.argv[2:]], plugins=[Observe()])
finally:
    out.write_text(json.dumps(observations, indent=2) + "\n")
sys.exit(status)
