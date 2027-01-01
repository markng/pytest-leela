"""Independent arithmetic reductions; no external corpus or network required."""

import ast

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.import_hook import apply_mutation
from pytest_leela.models import Mutant
from pytest_leela.order_hints import mutation_fingerprint
from pytest_leela.type_extractor import enrich_mutation_points


def describe_nested_arithmetic_sites():
    @pytest.mark.parametrize("expression", ["a + b + c", "a + b - c", "(a + b\n         + c)"])
    def it_changes_exactly_one_of_two_nodes_with_the_same_start(expression):
        source = f"def compute(a: int, b: int, c: int):\n    return {expression}\n"
        points = [p for p in find_mutation_points(source, "subject.py", "subject")
                  if p.node_type == "BinOp"]
        assert len(points) == 2  # A missing comparable mutant is not a pass.
        assert (points[0].lineno, points[0].col_offset) == (points[1].lineno, points[1].col_offset)
        assert points[0] != points[1]
        for index, point in enumerate(points):
            tree, applied = apply_mutation(source, Mutant(point, "Mult", index))
            assert applied
            expected = ast.parse(source)
            nodes = [n for n in ast.walk(expected) if isinstance(n, ast.BinOp)]
            nodes[index].op = ast.Mult()
            assert ast.dump(tree) == ast.dump(expected)

    def it_runs_each_generated_single_site_mutant_against_the_oracle(pytester):
        import json

        source = "def compute(a: int, b: int, c: int):\n    return a + b + c\n"
        target = pytester.makepyfile(subject=source)
        original = target.read_text()
        pytester.makefile(".toml", pyproject='[tool.pytest-leela]\noperators = ["arithmetic"]')
        pytester.makepyfile(test_subject='''
import json
from pathlib import Path
from subject import compute


def describe_computation():
    def it_checks_the_result():
        actual = compute(8, 2, 5)
        with Path("observed.jsonl").open("a") as stream:
            stream.write(json.dumps(actual) + "\\n")
        assert actual == 15
''')
        clean = pytester.runpytest_subprocess("-q")
        clean.assert_outcomes(passed=1)
        assert clean.ret == pytest.ExitCode.OK
        log = pytester.path / "observed.jsonl"
        assert json.loads(log.read_text()) == 15
        log.unlink()

        result = pytester.runpytest_subprocess("-q", "--leela", "--target", "subject.py")
        result.assert_outcomes(passed=1)
        assert result.ret == pytest.ExitCode.OK
        result.stdout.fnmatch_lines(["*Overall: 6/6 killed (100.0%)*"])
        observed = [json.loads(row) for row in log.read_text().splitlines()]
        assert observed[0] == 15
        # Outer and inner Add -> Sub, Mult, FloorDiv, not both operators at once.
        assert set(observed) == {15, 5, 50, 2, 11, 21, 9}
        assert target.read_text() == original

    def it_enriches_the_exact_node_and_accounts_for_its_dataflow():
        source = "def compute(a: int, b: int):\n    c = 1.5\n    return a + b + c\n"
        points = [p for p in find_mutation_points(source, "subject.py", "subject")
                  if p.node_type == "BinOp"]
        assert len(points) == 2
        enriched, stats = enrich_mutation_points(source, points)
        assert [p.inferred_type for p in enriched] == ["float", "int"]
        assert stats.from_assignment_dataflow == 1
        assert stats.from_annotations == 1
        assert [(p.end_lineno, p.end_col_offset) for p in enriched] == [
            (p.end_lineno, p.end_col_offset) for p in points]

    def it_distinguishes_order_hints_but_preserves_them_across_preceding_edits(tmp_path):
        source = "def compute(a: int, b: int, c: int):\n    return a + b + c\n"
        path = str(tmp_path / "subject.py")

        def fingerprints(text):
            points = [p for p in find_mutation_points(text, path, "subject")
                      if p.node_type == "BinOp"]
            assert len(points) == 2
            return [mutation_fingerprint(Mutant(p, "Sub", i), text, tmp_path)
                    for i, p in enumerate(points)]

        keys = fingerprints(source)
        assert None not in keys
        assert keys[0] != keys[1]
        assert fingerprints("# preceding edit\n\n" + source) == keys
