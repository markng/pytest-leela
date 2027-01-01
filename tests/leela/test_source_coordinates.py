"""Independent coordinate reductions, not copied benchmark fixtures."""

import json

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.runner import ProjectModuleScope, run_control, run_tests_for_mutant


@pytest.mark.parametrize("prefix", ['    label = "雪é"; ', '\t'])
def test_source_coordinates_reach_the_oracle(tmp_path, monkeypatch, prefix):
    # UTF-8 byte columns and literal tabs must identify the same AST site.
    source = "def measure():\n" + prefix + "return 8 + 5\n"
    target = tmp_path / "coordinate_subject.py"
    target.write_text(source)
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "test_coordinate.py").write_text('''
import json
from pathlib import Path
from coordinate_subject import measure

def test_measure():
    actual = measure()
    with Path("observed.jsonl").open("a") as stream:
        stream.write(json.dumps(actual) + "\\n")
    assert actual == 13
''')
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    point, = [p for p in find_mutation_points(source, str(target), "coordinate_subject")
              if p.original_op == "Add"]
    assert (point.lineno, point.col_offset) == (2, len((prefix + "return ").encode()))
    ids = ["test_coordinate.py::test_measure"]
    scope = ProjectModuleScope()
    control = run_control(ids, None, frozenset(), scope)
    assert control.error() is None and not control.failures()
    assert control.collector.total == 1
    result = run_tests_for_mutant(
        Mutant(point, "Sub", 809), {"coordinate_subject": source},
        {"coordinate_subject": str(target)}, test_ids=ids,
        test_times={ids[0]: 0.01}, scope=scope,
    )
    observed = [json.loads(row) for row in (tmp_path / "observed.jsonl").read_text().splitlines()]
    # Includes causal confirmation, not merely a mocked verdict.
    assert observed[0] == 13 and observed[1:] and set(observed[1:]) == {3}
    assert result.status == "killed" and result.error is None
    assert result.tests_run == 1
    assert result.killing_test == result.verified_killing_test == ids[0]
    assert target.read_text() == source
