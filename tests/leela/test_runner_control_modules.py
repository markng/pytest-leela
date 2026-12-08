"""Causal confirmation must reuse the caller's module-eviction snapshot."""

from unittest.mock import patch

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.runner import (
    ProjectModuleScope,
    precompute_user_modules,
    run_baseline,
    run_control,
    run_tests_for_mutant,
)


@pytest.mark.parametrize("supplied", [False, True], ids=["fallback", "reuse"])
def test_causal_confirmation_reuses_module_snapshot(tmp_path, monkeypatch, supplied):
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    source = "VALUE = 1 + 1\n"
    target = tmp_path / "snapshot_target.py"
    target.write_text(source)
    tests = tmp_path / "snapshot_tests"
    tests.mkdir()
    (tests / "test_value.py").write_text(
        "import pytest\n"
        "from snapshot_target import VALUE\n"
        "@pytest.fixture\n"
        "def value():\n"
        "    assert VALUE == 2, 'mutant breaks setup'\n"
        "    return VALUE\n"
        "def test_value(value):\n"
        "    assert value == 2\n"
    )
    scope = ProjectModuleScope(str(tmp_path))
    # The caller's nonempty snapshot predates the initial mutant's eviction.
    known = frozenset({"snapshot_target"})
    baseline = run_baseline(None, str(tests), known, scope)
    assert baseline.error() is None
    assert baseline.failures() == []
    point = next(
        p for p in find_mutation_points(source, str(target), "snapshot_target")
        if p.original_op == "Add"
    )
    mutant = Mutant(point, "Sub", 0)
    with (
        patch("pytest_leela.runner.precompute_user_modules",
              wraps=precompute_user_modules) as scan,
        patch("pytest_leela.runner.run_control", wraps=run_control) as control,
    ):
        result = run_tests_for_mutant(
            mutant, {"snapshot_target": source}, {"snapshot_target": str(target)},
            test_dir=str(tests), scope=scope,
            known_user_modules=known if supplied else None,
        )
    # Real setup failure, clean control, recurring mutant setup failure:
    # not a call-phase shortcut, runner error, or ambient failure.
    assert result.status == "killed", result
    assert result.error is None
    assert result.killing_test == "snapshot_tests/test_value.py::test_value"
    assert control.call_count == 1
    if supplied:
        assert control.call_args.args[2] is known
        scan.assert_not_called()
    else:
        scan.assert_called_once_with(scope)
    clean = run_control(None, str(tests), known, scope)
    assert clean.error() is None
    assert clean.failures() == []
