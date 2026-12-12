"""Import coverage must not make the first importer the only consumer."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from pytest_leela.ast_analysis import import_time_positions
from pytest_leela.models import CoverageMap, Mutant, MutationPoint

FIXTURE = Path(__file__).parent / "fixtures" / "lazy_import_logger"
DELEGATE = "test_toy.py::describe_entry::it_delegates"
EMIT = "test_toy.py::describe_emission::it_emits_an_exception_record"


def describe_import_time_positions():
    def it_separates_eager_expressions_from_deferred_bodies():
        source = '''\
value = make()
if condition():
    other = make()
class Example:
    value = make()
    @decorate(1 + 2)
    def method(self, arg=1 + 2) -> kind(1 + 2):
        local = make()
        return 1 + 2
async def later(arg=1 + 2):
    return 1 + 2
callback = lambda arg=1 + 2: 3 + 4
'''
        positions = import_time_positions(source)
        eager_lines = {line for line, _ in positions}
        assert {1, 2, 3, 4, 5, 6, 7, 10, 12} <= eager_lines
        assert not {8, 9, 11} & eager_lines
        assert (12, source.splitlines()[11].index("1 + 2")) in positions
        assert (12, source.splitlines()[11].index("3 + 4")) not in positions

    def it_keeps_definitions_inside_a_deferred_body_deferred():
        positions = import_time_positions('''\
def outer():
    class Inner:
        value = make()
    @decorate()
    def inner(arg=make()):
        return make()
''')
        assert positions == {(1, 0)}


def describe_import_time_test_selection():
    @pytest.mark.parametrize("selected", [[DELEGATE, EMIT], [EMIT], None])
    def it_uses_the_session_selection_not_the_first_importer(selected):
        from pytest_leela.engine import Engine
        point = MutationPoint("toy.py", "toy", 3, 9, "Assign", "assignment", None)
        mutant = Mutant(point, "rhs_to_none", 0)
        coverage = CoverageMap()
        coverage.add("toy.py", 3, DELEGATE)
        assert Engine._tests_for(mutant, None, selected) == selected
        assert Engine._tests_for(mutant, coverage, selected) == [DELEGATE]


def describe_lazy_import_logger():
    @pytest.mark.parametrize("scenario", ["forward", "reversed", "alone", "cold", "original"])
    def it_observes_the_logger_mutation_independently_of_order(tmp_path, scenario):
        for path in FIXTURE.iterdir():
            if path.is_file():
                shutil.copyfile(path, tmp_path / path.name.removesuffix(".txt"))
        target = tmp_path / "toy.py"
        original = target.read_text()
        if scenario == "cold":
            target.write_text(original.replace("logging.getLogger(__name__)", "None"))
        ids = {
            "forward": [DELEGATE, EMIT], "reversed": [EMIT, DELEGATE],
            "alone": [EMIT], "cold": [DELEGATE, EMIT], "original": [DELEGATE, EMIT],
        }[scenario]
        args = [sys.executable, "-m", "pytest", "-q", *ids]
        native = scenario in {"forward", "reversed", "alone"}
        if native:
            args += ["--leela", "--target", "toy.py", "--max-cores", "1",
                     "--leela-jsonl", "events.jsonl"]
        env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                   PYTEST_PLUGINS="pytest_describe.plugin,pytest_leela.plugin",
                   PYTHONPATH=os.pathsep.join([str(tmp_path), str(Path(__file__).resolve().parents[2] / "src")]))
        completed = subprocess.run(args, cwd=tmp_path, env=env, capture_output=True,
                                   text=True, timeout=30)
        assert completed.returncode == (1 if scenario == "cold" else 0), completed.stdout + completed.stderr
        if native:
            event, = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text().splitlines()]
            assert event["replacement_op"] == "rhs_to_none"
            assert event["verdict"] == "killed", completed.stdout
            assert target.read_text() == original
        elif scenario == "cold":
            assert "AttributeError" in completed.stdout
        else:
            assert "2 passed" in completed.stdout
