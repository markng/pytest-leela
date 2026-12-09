"""Opt-in installed-package probe; invoke inside a bounded process.

IDs follow Engine's full-module, typed, default-category ordering before
selection. No external source is copied. Use reporting_status, not legacy kills.
"""
import hashlib
import importlib.metadata
import inspect
import json
from pathlib import Path
import sys

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.operators import mutations_for
from pytest_leela.runner import ProjectModuleScope, run_control, run_tests_for_mutant
from pytest_leela.type_extractor import enrich_mutation_points


def main(case):
    if case == "partition_all":
        import toolz.itertoolz as module
        function = module.partition_all
        expression = "lo = mid + 1"
        body = '''
import json
from pathlib import Path
from toolz.itertoolz import partition_all

def describe_partition():
    def it_preserves_the_iterator_tail():
        def record(value):
            with Path("observed.jsonl").open("a") as stream:
                stream.write(json.dumps(value) + "\\n")
        record("start")
        actual = []
        for item in partition_all(2, iter([1, 2, 3])):
            record(item)
            actual.append(item)
        record("done")
        assert actual == [(1, 2), (3,)]
'''
    elif case == "token_index":
        import sqlparse.sql as module
        function = module.TokenList.token_index
        expression = "return start + self.tokens[start:].index(token)"
        body = '''
import json
from pathlib import Path
from sqlparse.sql import Token, TokenList
from sqlparse import tokens

def describe_token_index():
    def it_offsets_integer_and_token_starts():
        items = [Token(tokens.Name, str(i)) for i in range(3)]
        subject = TokenList(items)
        actual = [subject.token_index(items[2], 1),
                  subject.token_index(items[2], items[1])]
        with Path("observed.jsonl").open("a") as stream:
            stream.write(json.dumps(actual) + "\\n")
        assert actual == [2, 2]
'''
    else:
        raise ValueError(case)
    path = Path(inspect.getsourcefile(module)).resolve()
    source = path.read_text()
    points = find_mutation_points(source, str(path), module.__name__)
    points, _ = enrich_mutation_points(source, points)
    mutants = []
    for point in points:
        for op in mutations_for(point):
            mutants.append(Mutant(point, op, len(mutants)))
    lines, first = inspect.getsourcelines(function)
    line = next(first + i for i, text in enumerate(lines) if expression in text)
    selected = [m for m in mutants if m.point.lineno == line
                and m.point.original_op == "Add" and m.replacement_op == "Sub"]
    assert len(selected) == 1, "missing/ambiguous comparable mutant is not a pass"
    mutant, = selected
    Path("describe_subject.py").write_text(body)
    Path("pytest.ini").write_text("[pytest]\n")
    ids = ["describe_subject.py"]
    scope = ProjectModuleScope()
    baseline = run_control(ids, None, frozenset(), scope)
    assert baseline.error() is None and not baseline.failures()
    assert baseline.collector.total == 1
    evidence = {"case": case, "id": mutant.mutant_id, "module": module.__name__,
                "line": line, "original": "Add", "replacement": "Sub",
                "baseline": "passed",
                "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                "leela_path": str(Path(sys.modules["pytest_leela"].__file__).resolve()),
                "leela_version": importlib.metadata.version("pytest-leela"),
                "dependency_version": importlib.metadata.version(module.__name__.split(".")[0])}
    Path("baseline.json").write_text(json.dumps(evidence))
    result = run_tests_for_mutant(mutant, {module.__name__: source},
                                  {module.__name__: str(path)}, test_ids=ids,
                                  test_times={ids[0]: 0.01}, scope=scope)
    evidence.update(status=result.reporting_status, killing_test=result.killing_test,
                    verified_killing_test=result.verified_killing_test,
                    error=result.error, seconds=result.time_seconds)
    control = run_control(ids, None, frozenset(), scope)
    assert control.error() is None and not control.failures()
    assert control.collector.total == 1
    assert path.read_text() == source
    evidence["post_control"] = "passed"
    evidence["source_unchanged"] = True
    Path("result.json").write_text(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main(sys.argv[1])
