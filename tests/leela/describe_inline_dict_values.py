"""Synthetic public payload exercised through the real engine."""
import ast
import json
import subprocess
from dataclasses import replace

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.import_hook import apply_mutation
from pytest_leela.models import Mutant
from pytest_leela.operators import DEFAULT_OPERATORS, build_allowed_keys, mutations_for

SOURCE = '''\
def deliver(send):
    send([
        {"phase": "ready", "ready": "ready"},
        {"phase": "ready"},
    ])
'''
CHECK = '''\
import json
from pathlib import Path
from subject import deliver


def describe_delivery():
    def it_preserves_the_exact_payload():
        received = []
        deliver(received.append)
        try:
            assert received == [[
                {"phase": "ready", "ready": "ready"},
                {"phase": "ready"},
            ]]
        except AssertionError:
            with Path("failures.jsonl").open("a") as stream:
                stream.write(json.dumps(received) + "\\n")
            raise
'''


def _git(path, *args):
    return subprocess.run(["git", *args], cwd=path, check=True,
                          capture_output=True, text=True).stdout


def _fixture(pytester, category=None):
    subject = pytester.makepyfile(subject=SOURCE)
    subject.write_text(SOURCE)
    pytester.makepyfile(test_subject=CHECK)
    if category:
        pytester.makefile(".toml", pyproject=f'[tool.pytest-leela]\noperators = ["{category}"]\n')
    return subject


def describe_inline_dictionary_value_proposal():
    def it_applies_one_exact_value_and_preserves_every_other_ast_field():
        points = find_mutation_points(SOURCE, "subject.py", "subject")
        assert len(points) == 3
        assert [(p.lineno, p.col_offset) for p in points] == [(3, 18), (3, 36), (4, 18)]
        for i, point in enumerate(points):
            assert mutations_for(point, allowed_keys=build_allowed_keys(DEFAULT_OPERATORS)) == []
            for categories in (("dict_value",), None):
                assert mutations_for(point, allowed_keys=build_allowed_keys(categories)) == ["empty_str"]
            tree, applied = apply_mutation(SOURCE, Mutant(point, "empty_str", i))
            assert applied
            expected = ast.parse(SOURCE)
            values = [v for n in ast.walk(expected) if isinstance(n, ast.Dict) for v in n.values]
            values[i].value = ""
            assert ast.dump(tree, include_attributes=True) == ast.dump(expected, include_attributes=True)

    @pytest.mark.parametrize(
        "node_type, original_op, replacement_op",
        [
            ("Constant", "other", "other"),
            ("Constant", "other", "empty_str"),
            ("Constant", "str_literal", "other"),
            ("Constant", "str_literal", "empty_str"),
            ("DictValue", "other", "other"),
            ("DictValue", "other", "empty_str"),
            ("DictValue", "str_literal", "other"),
        ],
    )
    def it_rejects_every_invalid_guard_combination_at_a_matching_value(
        node_type, original_op, replacement_op,
    ):
        # All seven invalid rows of the three-part guard must be no-ops,
        # even when the complete source span matches an eligible literal.
        point = find_mutation_points(SOURCE, "subject.py", "subject")[0]
        point = replace(point, node_type=node_type, original_op=original_op)
        tree, applied = apply_mutation(SOURCE, Mutant(point, replacement_op, 0))
        assert not applied
        assert ast.dump(tree, include_attributes=True) == ast.dump(
            ast.parse(SOURCE), include_attributes=True,
        )

    def it_limits_eligibility_to_direct_nonempty_string_values():
        source = '''\
plain = "ready"
items = ["ready"]
call("ready", phase="ready")
value = {"ready": "", "bytes": b"ready", "number": 1,
         "name": plain, "format": f"{plain}", **other,
         "nested": {"phase": "ready"}}
comp = {key: "ready" for key in items}
'''
        points = [p for p in find_mutation_points(source, "subject.py", "subject")
                  if p.node_type == "DictValue"]
        assert len(points) == 1
        tree, applied = apply_mutation(source, Mutant(points[0], "empty_str", 0))
        assert applied
        assert ast.dump(tree) == ast.dump(ast.parse(source.replace('"phase": "ready"', '"phase": ""')))

    @pytest.mark.parametrize("category", ["dict_value", "all"])
    def it_runs_real_assertion_kills_with_explicit_selection(pytester, category):
        subject = _fixture(pytester, category)
        result = pytester.runpytest_subprocess("-q", "--leela", "--target", "subject.py")
        assert result.ret == pytest.ExitCode.OK
        result.assert_outcomes(passed=1)
        result.stdout.fnmatch_lines(["*Overall: 3/3 killed (100.0%)*"])
        failures = [json.loads(row) for row in (pytester.path / "failures.jsonl").read_text().splitlines()]
        expected = [
            [[{"phase": "", "ready": "ready"}, {"phase": "ready"}]],
            [[{"phase": "ready", "ready": ""}, {"phase": "ready"}]],
            [[{"phase": "ready", "ready": "ready"}, {"phase": ""}]],
        ]
        assert all(payload in failures for payload in expected)
        assert all(payload in expected for payload in failures)
        assert subject.read_text() == SOURCE

    def it_leaves_the_default_engine_candidate_set_unchanged(pytester):
        _fixture(pytester)
        result = pytester.runpytest_subprocess("-q", "--leela", "--target", "subject.py")
        assert result.ret == pytest.ExitCode.OK
        result.assert_outcomes(passed=1)
        assert "Mutants: 0 candidates, 0 pruned" in result.stdout.str()
        assert not (pytester.path / "failures.jsonl").exists()

    @pytest.mark.parametrize("changed_line, count", [(3, 2), (4, 1), (2, 0)])
    def it_filters_opt_in_candidates_by_the_value_start_line(pytester, monkeypatch, changed_line, count):
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
        subject = _fixture(pytester, "dict_value")
        _git(pytester.path, "init", "-q", "--template=")
        _git(pytester.path, "add", ".")
        _git(pytester.path, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "commit", "-qm", "base")
        lines = SOURCE.splitlines(keepends=True)
        lines[changed_line - 1] = lines[changed_line - 1].rstrip() + "  # changed\n"
        subject.write_text("".join(lines))
        result = pytester.runpytest_subprocess("-q", "--leela", "--target", "subject.py", "--diff", "HEAD")
        assert result.ret == pytest.ExitCode.OK
        result.assert_outcomes(passed=1)
        assert f"Mutants: {count} candidates, 0 pruned" in result.stdout.str()
        if count:
            assert f"Overall: {count}/{count} killed (100.0%)" in result.stdout.str()
        else:
            assert "Overall: N/A (nothing to test)" in result.stdout.str()
