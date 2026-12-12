"""Conditional-expression attribution without nested pytest sessions."""
from dataclasses import replace

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import CoverageMap, Mutant, MutationPoint


def describe_multiline_conditional_selection():
    @pytest.fixture
    def point():
        return MutationPoint("calc.py", "calc", 4, 12, "IfExp", "ternary", None,
                             end_lineno=6, end_col_offset=21)

    @pytest.mark.parametrize("replacement", ["always_true", "always_false", "swap_branches"])
    def it_includes_guard_and_branch_tests_in_sorted_order(point, replacement):
        from pytest_leela.engine import Engine
        coverage = CoverageMap()
        coverage.add("calc.py", 4, "z_true")
        coverage.add("calc.py", 5, "a_false")
        coverage.add("calc.py", 6, "a_false")
        coverage.add("calc.py", 7, "outside")
        coverage.add("other.py", 5, "other_file")
        mutant = Mutant(point, replacement, 1)
        assert Engine._tests_for(mutant, coverage, ["fallback"]) == ["a_false", "z_true"]
        assert Engine._covering_tests(mutant, coverage) == {"a_false", "z_true"}

    def it_selects_a_later_guard_without_first_line_coverage(point):
        from pytest_leela.engine import Engine
        coverage = CoverageMap()
        coverage.add("calc.py", 5, "guard")
        assert Engine._tests_for(Mutant(point, "always_true", 1), coverage,
                                 ["guard", "unrelated"]) == ["guard"]

    @pytest.mark.parametrize("coverage", [None, CoverageMap()])
    @pytest.mark.parametrize("fallback", [None, ["session_b", "session_a"]])
    def it_preserves_the_no_coverage_fallback(point, coverage, fallback):
        from pytest_leela.engine import Engine
        assert Engine._tests_for(Mutant(point, "always_true", 1), coverage, fallback) is fallback

    @pytest.mark.parametrize("changes", [{"end_lineno": None}, {"node_type": "BinOp"}])
    def it_keeps_legacy_and_other_node_attribution(point, changes):
        from pytest_leela.engine import Engine
        coverage = CoverageMap()
        coverage.add("calc.py", 4, "start")
        coverage.add("calc.py", 5, "later")
        mutant = Mutant(replace(point, **changes), "always_true", 1)
        assert Engine._tests_for(mutant, coverage, None) == ["start"]

    def it_records_the_full_expression_span():
        source = 'def f(flag):\n    return dict(value=(\n        "yes"\n        if flag\n        else "no"\n    ))\n'
        points = find_mutation_points(source, "calc.py", "calc")
        point, = [p for p in points if p.node_type == "IfExp"]
        assert (point.lineno, point.end_lineno) == (3, 5)
        assert (point.col_offset, point.end_col_offset) == (8, 17)

    def it_selects_both_real_traced_keyword_expression_paths(tmp_path):
        from pytest_leela.engine import Engine
        from pytest_leela.coverage_tracker import _LineTracer

        path = str(tmp_path / "calc.py")
        source = ('def choose(flag):\n    return dict(value=(\n'
                  '        "yes"\n        if flag\n        else "no"\n    ))["value"]\n')
        namespace = {}
        exec(compile(source, path, "exec"), namespace)
        coverage = CoverageMap()
        for flag, test_id, expected in [(True, "true", "yes"), (False, "false", "no")]:
            tracer = _LineTracer({path})
            tracer.start()
            try:
                assert namespace["choose"](flag) == expected
            finally:
                hits = tracer.stop()
            for filename, line in hits:
                coverage.add(filename, line, test_id)
        assert coverage.tests_for(path, 3) == {"true"}
        assert coverage.tests_for(path, 4) == {"true", "false"}
        point, = [p for p in find_mutation_points(source, path, "calc")
                  if p.node_type == "IfExp"]
        assert Engine._tests_for(Mutant(point, "always_true", 1), coverage, None) == ["false", "true"]
