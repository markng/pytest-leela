"""Tests for pytest_leela.engine."""

import importlib.util
import os
import struct
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from pytest_leela.import_hook import MutatingFinder
from pytest_leela.models import (
    CoverageMap,
    Mutant,
    MutantResult,
    MutantTiming,
    MutationPoint,
    MutationProgress,
    RunResult,
)
from pytest_leela.operators import build_allowed_keys
from pytest_leela.resources import ResourceLimits
from pytest_leela.runner import ProjectModuleScope, run_baseline


def describe_engine():
    def it_is_importable():
        from pytest_leela.engine import Engine
        from pytest_leela.engine import Engine

        assert Engine is not None


def _make_dummy_finder() -> MutatingFinder:
    """Create a MutatingFinder with minimal dummy data."""
    point = MutationPoint(
        file_path="dummy.py",
        module_name="dummy",
        lineno=1,
        col_offset=0,
        node_type="BinOp",
        original_op="Add",
        inferred_type=None,
    )
    mutant = Mutant(point=point, replacement_op="Sub", mutant_id=0)
    return MutatingFinder(target_modules={"dummy": "x = 1"}, mutant=mutant)


def describe_clean_process_state():
    def it_removes_stale_mutating_finders_from_meta_path():
        """Kills engine.py line 67: not isinstance(f, MutatingFinder) → isinstance(...)."""
        from pytest_leela.engine import _clean_process_state
        stale_finder = _make_dummy_finder()
        original_meta_path = sys.meta_path[:]
        try:
            sys.meta_path.insert(0, stale_finder)
            assert stale_finder in sys.meta_path

            _clean_process_state()

            assert stale_finder not in sys.meta_path
        finally:
            sys.meta_path[:] = original_meta_path

    def it_preserves_non_mutating_finders_in_meta_path():
        from pytest_leela.engine import _clean_process_state
        original_meta_path = sys.meta_path[:]
        original_non_mutating = [
            f for f in sys.meta_path if not isinstance(f, MutatingFinder)
        ]
        stale_finder = _make_dummy_finder()
        try:
            sys.meta_path.insert(0, stale_finder)

            _clean_process_state()

            remaining = [f for f in sys.meta_path if not isinstance(f, MutatingFinder)]
            assert remaining == original_non_mutating
        finally:
            sys.meta_path[:] = original_meta_path

    def it_removes_modules_loaded_from_temp_directories():
        from pytest_leela.engine import _clean_process_state
        tmp_dir = tempfile.gettempdir()
        fake_mod = types.ModuleType("_stale_tmp_fixture_mod")
        fake_mod.__file__ = os.path.join(tmp_dir, "stale_target.py")
        try:
            sys.modules["_stale_tmp_fixture_mod"] = fake_mod
            assert "_stale_tmp_fixture_mod" in sys.modules

            _clean_process_state()

            assert "_stale_tmp_fixture_mod" not in sys.modules
        finally:
            sys.modules.pop("_stale_tmp_fixture_mod", None)

    def it_keeps_installed_packages_from_a_venv_under_the_temp_dir(monkeypatch):
        """A project whose virtualenv lives under /tmp must keep its packages:
        evicting them breaks C-extension re-imports in every inner run."""
        from pytest_leela.engine import _clean_process_state
        fake_mod = types.ModuleType("_tmp_venv_pkg_mod")
        fake_mod.__file__ = os.path.join(
            tempfile.gettempdir(), "proj", ".venv", "site-packages", "pkg.py"
        )
        monkeypatch.setitem(sys.modules, "_tmp_venv_pkg_mod", fake_mod)

        _clean_process_state()

        assert sys.modules["_tmp_venv_pkg_mod"] is fake_mod

    def it_keeps_leela_modules_loaded_from_the_temp_dir(monkeypatch):
        """A leela checkout under /tmp must not lose its own modules."""
        from pytest_leela.engine import _clean_process_state
        fake_mod = types.ModuleType("pytest_leela._tmp_checkout_mod")
        fake_mod.__file__ = os.path.join(tempfile.gettempdir(), "src", "m.py")
        monkeypatch.setitem(sys.modules, "pytest_leela._tmp_checkout_mod", fake_mod)

        _clean_process_state()

        assert sys.modules["pytest_leela._tmp_checkout_mod"] is fake_mod

    def it_keeps_non_temp_modules():
        from pytest_leela.engine import _clean_process_state
        original_keys = set(sys.modules.keys())

        _clean_process_state()

        # All non-temp modules should still be present
        for key in original_keys:
            mod = sys.modules.get(key)
            if mod is None:
                continue
            mod_file = getattr(mod, "__file__", None)
            if mod_file is None:
                assert key in sys.modules
            elif not mod_file.startswith(tempfile.gettempdir() + os.sep):
                assert key in sys.modules


def describe_module_name_from_path():
    def it_converts_nested_path_to_dotted_name(tmp_path, monkeypatch):
        from pytest_leela.engine import _module_name_from_path
        monkeypatch.chdir(tmp_path)
        file_path = str(tmp_path / "src" / "foo" / "bar.py")
        result = _module_name_from_path(file_path)
        assert result == "src.foo.bar"

    def it_converts_single_file_to_module_name(tmp_path, monkeypatch):
        from pytest_leela.engine import _module_name_from_path
        monkeypatch.chdir(tmp_path)
        file_path = str(tmp_path / "mymodule.py")
        result = _module_name_from_path(file_path)
        assert result == "mymodule"

    def it_preserves_path_without_py_suffix(tmp_path, monkeypatch):
        from pytest_leela.engine import _module_name_from_path
        monkeypatch.chdir(tmp_path)
        file_path = str(tmp_path / "pkg" / "data")
        result = _module_name_from_path(file_path)
        assert result == "pkg.data"

    def it_prefers_longest_sys_path_match(tmp_path, monkeypatch):
        """When multiple sys.path entries match, pick the longest (most specific)."""
        from pytest_leela.engine import _module_name_from_path
        src_dir = tmp_path / "src"
        pkg_dir = src_dir / "mypkg"
        pkg_dir.mkdir(parents=True)
        target = pkg_dir / "mod.py"
        target.write_text("x = 1\n")

        # Both tmp_path and src_dir are on sys.path
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(src_dir))
        monkeypatch.syspath_prepend(str(tmp_path))

        result = _module_name_from_path(str(target))
        # src_dir is longer and more specific, so module is mypkg.mod
        assert result == "mypkg.mod"

    def it_falls_back_to_cwd_when_no_sys_path_match(tmp_path, monkeypatch):
        """When file is not under any sys.path entry, use CWD-relative."""
        from pytest_leela.engine import _module_name_from_path
        monkeypatch.chdir(tmp_path)
        # Clear sys.path of anything that matches
        original_path = sys.path.copy()
        monkeypatch.setattr("sys.path", ["/nonexistent"])

        file_path = str(tmp_path / "standalone.py")
        result = _module_name_from_path(file_path)
        assert result == "standalone"


def describe_Engine_run():
    def it_finds_and_kills_mutants_in_a_tiny_module(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        target = tmp_path / "eng_target.py"
        target.write_text("def add(a, b):\n    return a + b\n")

        test_dir = tmp_path / "eng_tests"
        test_dir.mkdir()
        (test_dir / "test_eng_target.py").write_text(
            "from eng_target import add\n\n"
            "def test_add():\n"
            "    assert add(1, 2) == 3\n\n"
            "def test_add_zero():\n"
            "    assert add(0, 0) == 0\n"
        )

        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        engine = Engine(use_types=False, use_coverage=False)
        result = engine.run([str(target)], str(test_dir))

        assert isinstance(result, RunResult)
        # BinOp Add -> [Sub, Mult] and Return expr -> [None] = 3 mutants
        assert result.total_mutants >= 2
        assert result.mutants_tested >= 2
        assert result.killed >= 1
        assert result.wall_time_seconds > 0

    @pytest.mark.parametrize("package", ["identity_pkg", "identity_pkg.nested"])
    def it_applies_initializer_mutations_to_the_package_identity(
        tmp_path, monkeypatch, package
    ):
        # Minimized from the historical cachetools.__init__ mis-targeting:
        # a real package import must execute the mutant, not the original.
        from pytest_leela.engine import Engine
        package_dir = tmp_path
        for part in package.split("."):
            package_dir /= part
            package_dir.mkdir()
            (package_dir / "__init__.py").write_text("")
        target = package_dir / "__init__.py"
        target.write_text(
            "from .sibling import VALUE\n\n"
            "def value():\n"
            "    return VALUE\n"
        )
        (package_dir / "sibling.py").write_text("VALUE = 7\n")
        # Keep inner pytest node IDs independent of parent configuration.
        (tmp_path / "pytest.ini").write_text("[pytest]\n")
        test_dir = tmp_path / "checks"
        test_dir.mkdir()
        (test_dir / "test_identity.py").write_text(
            f"import {package} as subject\n"
            "import sys\n\n"
            "def test_value():\n"
            f"    assert subject is sys.modules[{package!r}]\n"
            f"    assert subject.__package__ == {package!r}\n"
            "    assert subject.__spec__.submodule_search_locations is not None\n"
            "    assert subject.value() == 7\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        result = Engine(
            use_types=False, use_coverage=False, enabled_categories=["return"]
        ).run([str(target)], str(test_dir))

        assert result.total_mutants == result.mutants_tested == 1
        [verdict] = result.results
        assert verdict.mutant.point.module_name == package
        assert verdict.mutant.replacement_op == "None"
        assert verdict.status == "killed"
        assert verdict.verified_killing_test == "checks/test_identity.py::test_value"

    def it_reports_wall_time_as_positive(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        target = tmp_path / "eng_t2.py"
        target.write_text("def noop():\n    return 1\n")
        test_dir = tmp_path / "eng_t2_tests"
        test_dir.mkdir()
        (test_dir / "test_noop.py").write_text(
            "from eng_t2 import noop\n\ndef test_noop():\n    assert noop() == 1\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        engine = Engine(use_types=False, use_coverage=False)
        result = engine.run([str(target)], str(test_dir))
        # wall_time = time.monotonic() - start; start < end, so positive
        assert result.wall_time_seconds > 0

    def it_counts_total_mutants_including_pruned(tmp_path, monkeypatch):
        """total_mutants = len(all_mutants) + total_pruned."""
        from pytest_leela.engine import Engine
        target = tmp_path / "eng_t3.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        test_dir = tmp_path / "eng_t3_tests"
        test_dir.mkdir()
        (test_dir / "test_t3.py").write_text(
            "from eng_t3 import add\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        engine = Engine(use_types=False, use_coverage=False)
        result = engine.run([str(target)], str(test_dir))
        # total_mutants should be at least mutants_tested + mutants_pruned
        assert result.total_mutants == result.mutants_tested + result.mutants_pruned

    def it_adds_pruned_count_to_total_mutants(tmp_path, monkeypatch):
        """total_mutants = len(all_mutants) + total_pruned (not minus).

        Kills line 108: + → -
        """
        from pytest_leela.engine import Engine
        target = tmp_path / "t_pruned.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        test_dir = tmp_path / "t_pruned_tests"
        test_dir.mkdir()
        (test_dir / "test_pruned.py").write_text(
            "from t_pruned import add\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        # Mock count_pruned to return a non-zero value so + vs - matters
        with patch("pytest_leela.engine.count_pruned", return_value=5):
            engine = Engine(use_types=False, use_coverage=False)
            result = engine.run([str(target)], str(test_dir))

        assert result.mutants_pruned == 5
        assert result.total_mutants == result.mutants_tested + 5

    def it_tests_only_mutants_on_diff_changed_lines(tmp_path, monkeypatch):
        """diff_base filters mutants to only changed lines.

        Kills line 116: and → or, in → not in
        Kills line 117: in → not in
        """
        from pytest_leela.engine import Engine
        target = tmp_path / "t_diff.py"
        target.write_text(
            "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n"
        )
        abs_target = os.path.abspath(str(target))
        test_dir = tmp_path / "t_diff_tests"
        test_dir.mkdir()
        (test_dir / "test_diff.py").write_text(
            "from t_diff import add, sub\n\n"
            "def test_add():\n"
            "    assert add(1, 2) == 3\n\n"
            "def test_sub():\n"
            "    assert sub(3, 1) == 2\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        engine = Engine(use_types=False, use_coverage=False)

        # Baseline: all mutants tested (no diff filter)
        result_all = engine.run([str(target)], str(test_dir))
        all_lines = {r.mutant.point.lineno for r in result_all.results}
        assert len(all_lines) > 1, "need mutants on multiple lines"

        # With diff_base: only line 2 changed
        with patch("pytest_leela.engine.changed_lines") as mock_cl:
            mock_cl.return_value = {abs_target: {2}}
            result_diff = engine.run([str(target)], str(test_dir), diff_base="main")

        # Fewer mutants tested (only line 2), and all on line 2
        assert 0 < result_diff.mutants_tested < result_all.mutants_tested
        tested_lines = {r.mutant.point.lineno for r in result_diff.results}
        assert tested_lines == {2}

    def it_counts_candidates_and_pruned_over_changed_lines_only(tmp_path, monkeypatch):
        """Regression: under --diff the summary counted every mutation point
        in the file as a candidate ("159 candidates" for 88 run)."""
        from pytest_leela.engine import Engine
        target = tmp_path / "t_diffcount.py"
        target.write_text(
            "def join(a: str, b: str) -> str:\n    return a + b\n\n"
            "def add(a: int, b: int) -> int:\n    return a + b\n"
        )
        abs_target = os.path.abspath(str(target))
        test_dir = tmp_path / "t_diffcount_tests"
        test_dir.mkdir()
        (test_dir / "test_diffcount.py").write_text(
            "from t_diffcount import add, join\n\n"
            "def test_add():\n"
            "    assert add(1, 2) == 3\n\n"
            "def test_join():\n"
            "    assert join('a', 'b') == 'ab'\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        engine = Engine(use_types=True, use_coverage=False)

        result_all = engine.run([str(target)], str(test_dir))
        with patch("pytest_leela.engine.changed_lines") as mock_cl:
            mock_cl.return_value = {abs_target: {5}}
            result_diff = engine.run([str(target)], str(test_dir), diff_base="main")

        # Whole file: str + on line 2 loses Sub and Mult, and the int return
        # on line 5 loses return None.  Line 5 alone: only the latter.
        assert result_all.mutants_pruned == 3
        assert result_diff.mutants_pruned == 1
        assert result_diff.total_mutants == result_diff.mutants_tested + 1
        # Enrichment covers the same lines: + and return on each of 2 lines.
        assert result_all.enrichment_stats.from_annotations == 4
        assert result_diff.enrichment_stats.from_annotations == 2
        assert {r.mutant.point.lineno for r in result_diff.results} == {5}
        mock_cl.assert_called_once_with("main")

    def it_stops_testing_when_memory_limit_exceeded(tmp_path, monkeypatch):
        """Engine breaks when is_memory_ok returns False.

        Kills line 129: not x → x
        """
        from pytest_leela.engine import Engine
        target = tmp_path / "t_mem.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        test_dir = tmp_path / "t_mem_tests"
        test_dir.mkdir()
        (test_dir / "test_mem.py").write_text(
            "from t_mem import add\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        limits = ResourceLimits(max_memory_percent=90)

        # is_memory_ok returns False → engine should break immediately
        with (
            patch("pytest_leela.engine.is_memory_ok", return_value=False),
            patch("pytest_leela.engine.apply_limits"),
        ):
            engine = Engine(use_types=False, use_coverage=False)
            result = engine.run([str(target)], str(test_dir), limits=limits)

        assert result.total_mutants > 0
        assert result.mutants_tested == 0

    def it_computes_wall_time_as_monotonic_difference(tmp_path, monkeypatch):
        """wall_time = end - start, not end + start or end * start.

        Kills line 151: - → + and - → *
        """
        from pytest_leela.engine import Engine
        target = tmp_path / "t_time.py"
        # Assignment only — no mutation points, so no mutant runs
        target.write_text("x = 1\n")
        test_dir = tmp_path / "t_time_tests"
        test_dir.mkdir()
        (test_dir / "test_time.py").write_text("def test_pass():\n    pass\n")
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        mock_time = MagicMock()
        mock_time.monotonic.side_effect = [1000.0, 1000.5]

        with patch("pytest_leela.engine.time", mock_time):
            engine = Engine(use_types=False, use_coverage=False)
            result = engine.run([str(target)], str(test_dir))

        # 1000.5 - 1000.0 = 0.5 (not 2000.5 from + or 1000500.0 from *)
        assert result.wall_time_seconds == pytest.approx(0.5)

    def it_populates_coverage_map_in_run_result(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        target = tmp_path / "eng_cov.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        test_dir = tmp_path / "eng_cov_tests"
        test_dir.mkdir()
        (test_dir / "test_eng_cov.py").write_text(
            "from eng_cov import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        engine = Engine(use_types=False, use_coverage=True)
        result = engine.run([str(target)], str(test_dir))

        assert result.coverage_map is not None
        assert isinstance(result.coverage_map, CoverageMap)

    def it_sets_coverage_map_to_none_when_coverage_disabled(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        target = tmp_path / "eng_nocov.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        test_dir = tmp_path / "eng_nocov_tests"
        test_dir.mkdir()
        (test_dir / "test_eng_nocov.py").write_text(
            "from eng_nocov import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        engine = Engine(use_types=False, use_coverage=False)
        result = engine.run([str(target)], str(test_dir))

        assert result.coverage_map is None

    def it_populates_target_sources_keyed_by_file_path(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        target = tmp_path / "eng_src.py"
        source = "def add(a, b):\n    return a + b\n"
        target.write_text(source)
        test_dir = tmp_path / "eng_src_tests"
        test_dir.mkdir()
        (test_dir / "test_eng_src.py").write_text(
            "from eng_src import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        engine = Engine(use_types=False, use_coverage=False)
        result = engine.run([str(target)], str(test_dir))

        abs_target = os.path.abspath(str(target))
        assert abs_target in result.target_sources
        assert result.target_sources[abs_target] == source

    def it_kills_mutants_in_module_that_references_dunder_file_at_top_level(
        tmp_path, monkeypatch
    ):
        """Regression for pith-task 0b048dd4: a target module that references
        __file__ at module scope must still produce killed mutants for code
        the tests would otherwise catch.

        Pre-fix, MutatingLoader.exec_module did not populate module.__file__
        before exec.  The mutated import raised NameError on the
        ``Path(__file__)`` line, the harness counted that as 'no tests
        killed this mutant', and every BinOp mutant on ``x * 2`` was
        mis-reported as SURVIVED — even though ``test_double`` would have
        caught any of them.
        """
        from pytest_leela.engine import Engine
        target = tmp_path / "uses_file.py"
        target.write_text(
            "from pathlib import Path\n"
            "BASE = Path(__file__).resolve().parent\n"
            "MARKER = BASE.name\n"
            "\n"
            "def double(x):\n"
            "    return x * 2\n"
        )
        test_dir = tmp_path / "uses_file_tests"
        test_dir.mkdir()
        (test_dir / "test_uses_file.py").write_text(
            "from uses_file import double\n\n"
            "def test_double():\n"
            "    assert double(3) == 6\n"
        )

        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        engine = Engine(use_types=False, use_coverage=False)
        result = engine.run([str(target)], str(test_dir))

        binop_results = [
            r for r in result.results if r.mutant.point.node_type == "BinOp"
        ]
        assert binop_results, "expected at least one BinOp mutant on `x * 2`"
        survived = [
            (r.mutant.point.lineno, r.mutant.replacement_op)
            for r in binop_results
            if not r.killed
        ]
        assert not survived, (
            "module-scope __file__ should not cause false-positive SURVIVED; "
            f"got survivors: {survived}"
        )


def describe_Engine_mutation_progress():
    def it_counts_recorded_outcomes_without_counting_pruned_or_unrun_mutants(
        tmp_path, monkeypatch
    ):
        from pytest_leela.engine import Engine
        target = tmp_path / "progress_target.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        monkeypatch.chdir(tmp_path)
        events: list[MutationProgress] = []

        def record_error(mutant, *args, **kwargs):
            assert events[-1].active == mutant  # visible before slow test work starts
            return MutantResult(mutant, False, 0, None, 0.0, error="probe error")

        limits = ResourceLimits(max_memory_percent=90)
        with (
            patch.object(Engine, "_check_baseline"),
            patch("pytest_leela.engine.apply_limits"),
            patch("pytest_leela.engine.count_pruned", return_value=2),
            patch("pytest_leela.engine.is_memory_ok", side_effect=[True, False]),
            patch("pytest_leela.engine.run_tests_for_mutant", side_effect=record_error),
        ):
            result = Engine(use_coverage=False).run(
                [str(target)], limits=limits, on_progress=events.append
            )

        runnable = result.total_mutants - result.mutants_pruned
        assert runnable > 1
        assert result.mutants_tested == len(result.errors) == 1
        assert events == [
            MutationProgress("baseline", 0, runnable, 2),
            MutationProgress("mutation", 0, runnable, 2, result.results[0].mutant),
            MutationProgress("memory limit", 1, runnable, 2),
        ]

    def it_reports_zero_without_starting_baseline_or_a_mutant(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        target = tmp_path / "empty_target.py"
        target.write_text("name = None\n")
        monkeypatch.chdir(tmp_path)
        events: list[MutationProgress] = []
        timings: list[MutantTiming] = []
        with patch.object(Engine, "_check_baseline") as baseline:
            result = Engine(use_coverage=False).run(
                [str(target)], on_progress=events.append, on_mutant_timing=timings.append
            )

        assert result.mutants_tested == 0
        assert events == [MutationProgress("done", 0, 0, 0)]
        assert timings == []
        baseline.assert_not_called()


def describe_Engine_mutant_timing():
    @pytest.mark.parametrize(
        "steps, status, wall_seconds, inner_seconds, killing_test",
        [
            (
                [("setup", 2), ("control", 3), ("setup", 4)],
                "killed", 9, 4, "test_a.py::test_a",
            ),
            ([("crash", 2)], "error", 2, 2, None),
            ([("timeout", 5)], "killed", 5, 5, "<timeout>"),
            ([("pass", 1)], "survived", 1, 1, None),
        ],
        ids=["confirmation", "error", "timeout", "survived"],
    )
    def it_times_the_complete_runner_call_without_changing_its_result(
        tmp_path, monkeypatch, steps, status, wall_seconds, inner_seconds, killing_test
    ):
        from pytest_leela.engine import Engine
        from pytest_leela.runner import InnerSession, _failure_evidence

        target = tmp_path / "timed.py"
        target.write_text("def value():\n    return True\n")
        monkeypatch.chdir(tmp_path)
        nodeid = "test_a.py::test_a"
        now = 100.0
        clock = types.SimpleNamespace(monotonic=lambda: now)
        remaining = iter(steps)
        events: list[MutationProgress | MutantTiming] = []

        def check_baseline(test_ids, *_):
            nonlocal now
            assert test_ids == [[nodeid]]
            now += 10

        def run_pytest(session):
            nonlocal now
            phase, seconds = next(remaining)
            assert isinstance(events[-1], MutationProgress)
            assert events[-1].phase == "mutation"
            assert session.test_ids == [nodeid]
            assert (session.finder is None) == (phase == "control")
            now += seconds
            if phase == "setup":
                session.collector.errors.append(nodeid)
                session.collector.failure_evidence["setup", nodeid] = _failure_evidence(
                    "setup", nodeid, ValueError("setup failed")
                )
            elif phase == "crash":
                session.crash = "pytest crashed: RuntimeError: boom"
            elif phase == "timeout":
                session.timed_out.set()
            else:
                session.collector.passed.append(nodeid)
                session.collector.total = 1

        with (
            patch.object(Engine, "_check_baseline", side_effect=check_baseline),
            patch.object(InnerSession, "_run_pytest", run_pytest),
            patch("pytest_leela.engine.time", clock),
            patch("pytest_leela.runner.time", clock),
        ):
            result = Engine(use_coverage=False).run(
                [str(target)],
                test_node_ids=[nodeid],
                on_progress=events.append,
                on_mutant_timing=events.append,
            )

        assert list(remaining) == []
        (recorded,) = result.results
        assert recorded.status == status
        assert recorded.error == (
            "pytest crashed: RuntimeError: boom" if status == "error" else None
        )
        assert recorded.killing_test == killing_test
        assert recorded.time_seconds == inner_seconds
        assert recorded.wall_time_seconds == wall_seconds
        assert result.wall_time_seconds == 10 + wall_seconds
        assert events == [
            MutationProgress("baseline", 0, 1, 0),
            MutationProgress("mutation", 0, 1, 0, recorded.mutant),
            MutantTiming(
                recorded.mutant, status, wall_seconds, error=recorded.error,
                timed_out=killing_test == "<timeout>",
            ),
            MutationProgress("done", 1, 1, 0),
        ]


def describe_Engine_enabled_categories():
    def it_stores_enabled_categories_as_none_by_default():
        from pytest_leela.engine import Engine
        engine = Engine()
        assert engine._enabled_categories is None

    def it_stores_enabled_categories_when_provided():
        from pytest_leela.engine import Engine
        engine = Engine(enabled_categories=["arithmetic", "comparison"])
        assert engine._enabled_categories == ["arithmetic", "comparison"]

    def it_precomputes_allowed_keys_as_none_by_default():
        from pytest_leela.engine import Engine
        engine = Engine()
        assert engine._allowed_keys is None

    def it_precomputes_allowed_keys_as_frozenset():
        from pytest_leela.engine import Engine
        engine = Engine(enabled_categories=["arithmetic", "comparison"])
        expected = build_allowed_keys(["arithmetic", "comparison"])
        assert engine._allowed_keys == expected
        assert isinstance(engine._allowed_keys, frozenset)

    def it_passes_allowed_keys_through_to_mutations_for(tmp_path, monkeypatch):
        """Verify precomputed allowed_keys is forwarded to mutations_for during run."""
        from pytest_leela.engine import Engine
        target = tmp_path / "cat_target.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        test_dir = tmp_path / "cat_tests"
        test_dir.mkdir()
        (test_dir / "test_cat.py").write_text(
            "from cat_target import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        captured_keys: list = []
        original_mutations_for = __import__(
            "pytest_leela.operators", fromlist=["mutations_for"]
        ).mutations_for

        def spy_mutations_for(point, use_types=True, allowed_keys=None):
            captured_keys.append(allowed_keys)
            return original_mutations_for(point, use_types, allowed_keys=allowed_keys)

        with patch("pytest_leela.engine.mutations_for", side_effect=spy_mutations_for):
            engine = Engine(
                use_types=False, use_coverage=False, enabled_categories=["arithmetic"]
            )
            engine.run([str(target)], str(test_dir))

        expected_keys = build_allowed_keys(["arithmetic"])
        assert len(captured_keys) > 0
        for keys in captured_keys:
            assert keys == expected_keys

    def it_passes_allowed_keys_through_to_count_pruned(tmp_path, monkeypatch):
        """Verify precomputed allowed_keys is forwarded to count_pruned during run."""
        from pytest_leela.engine import Engine
        target = tmp_path / "cat_pruned.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        test_dir = tmp_path / "cat_pruned_tests"
        test_dir.mkdir()
        (test_dir / "test_cat_pruned.py").write_text(
            "from cat_pruned import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        captured_keys: list = []
        original_count_pruned = __import__(
            "pytest_leela.operators", fromlist=["count_pruned"]
        ).count_pruned

        def spy_count_pruned(points, use_types=True, allowed_keys=None):
            captured_keys.append(allowed_keys)
            return original_count_pruned(points, use_types, allowed_keys=allowed_keys)

        with patch("pytest_leela.engine.count_pruned", side_effect=spy_count_pruned):
            engine = Engine(
                use_types=True, use_coverage=False, enabled_categories=["comparison"]
            )
            engine.run([str(target)], str(test_dir))

        expected_keys = build_allowed_keys(["comparison"])
        assert len(captured_keys) > 0
        for keys in captured_keys:
            assert keys == expected_keys

    def it_filters_mutants_when_category_restricts_operators(tmp_path, monkeypatch):
        """With only 'return' enabled, BinOp mutants should be excluded."""
        from pytest_leela.engine import Engine
        target = tmp_path / "cat_filter.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        test_dir = tmp_path / "cat_filter_tests"
        test_dir.mkdir()
        (test_dir / "test_cat_filter.py").write_text(
            "from cat_filter import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        # With all categories (None) — should get both BinOp and Return mutants
        engine_all = Engine(
            use_types=False, use_coverage=False, enabled_categories=None
        )
        result_all = engine_all.run([str(target)], str(test_dir))

        # With only 'return' — should get only Return mutants
        engine_return = Engine(
            use_types=False, use_coverage=False, enabled_categories=["return"]
        )
        result_return = engine_return.run([str(target)], str(test_dir))

        assert result_all.mutants_tested > result_return.mutants_tested
        for r in result_return.results:
            assert r.mutant.point.node_type == "Return"

    def it_is_backwards_compatible_with_none_categories(tmp_path, monkeypatch):
        """None categories = all operators, same as no filtering."""
        from pytest_leela.engine import Engine
        target = tmp_path / "cat_compat.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        test_dir = tmp_path / "cat_compat_tests"
        test_dir.mkdir()
        (test_dir / "test_cat_compat.py").write_text(
            "from cat_compat import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"
        )
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        engine_default = Engine(use_types=False, use_coverage=False)
        result_default = engine_default.run([str(target)], str(test_dir))

        engine_none = Engine(
            use_types=False, use_coverage=False, enabled_categories=None
        )
        result_none = engine_none.run([str(target)], str(test_dir))

        assert result_default.mutants_tested == result_none.mutants_tested
        assert result_default.total_mutants == result_none.total_mutants


def _skip_baseline():
    """These tests pin test-id selection, not the baseline check."""
    from pytest_leela.engine import Engine
    return patch.object(Engine, "_check_baseline")


def describe_Engine_run_pre_coverage_map():
    """Tests for the pre_coverage_map parameter of Engine.run."""

    def it_uses_pre_coverage_map_when_provided(tmp_path, monkeypatch):
        """When pre_coverage_map is provided, collect_coverage should NOT be called."""
        from pytest_leela.engine import Engine
        target = tmp_path / "precov_target.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        abs_target = os.path.abspath(str(target))
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        pre_cov = CoverageMap()
        for lineno in range(1, 5):
            pre_cov.add(abs_target, lineno, "tests/test_precov.py::test_add")

        with (
            patch("pytest_leela.engine.collect_coverage") as mock_collect,
            _skip_baseline(),
        ):
            engine = Engine(use_types=False, use_coverage=True)
            result = engine.run(
                [str(target)],
                test_node_ids=["tests/test_precov.py::test_add"],
                pre_coverage_map=pre_cov,
            )

        # collect_coverage should NOT have been called
        mock_collect.assert_not_called()
        # The coverage_map in the result should be our pre-built one
        assert result.coverage_map is pre_cov

    def it_falls_back_to_collect_coverage_when_no_pre_coverage_map(
        tmp_path, monkeypatch
    ):
        """When pre_coverage_map is None and use_coverage=True, collect_coverage is called."""
        from pytest_leela.engine import Engine
        target = tmp_path / "fallback_cov.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        fake_cov = CoverageMap()

        with (
            patch(
                "pytest_leela.engine.collect_coverage", return_value=fake_cov
            ) as mock_collect,
            _skip_baseline(),
        ):
            engine = Engine(use_types=False, use_coverage=True)
            result = engine.run(
                [str(target)],
                test_node_ids=["tests/test_fallback.py::test_add"],
                pre_coverage_map=None,
            )

        mock_collect.assert_called_once()
        assert result.coverage_map is fake_cov

    def it_skips_coverage_entirely_when_use_coverage_false_and_no_pre_map(
        tmp_path, monkeypatch
    ):
        """With use_coverage=False and no pre_coverage_map, coverage_map should be None."""
        from pytest_leela.engine import Engine
        target = tmp_path / "nocov_target.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        with (
            patch("pytest_leela.engine.collect_coverage") as mock_collect,
            _skip_baseline(),
        ):
            engine = Engine(use_types=False, use_coverage=False)
            result = engine.run(
                [str(target)],
                test_node_ids=["tests/test_nocov.py::test_add"],
                pre_coverage_map=None,
            )

        mock_collect.assert_not_called()
        assert result.coverage_map is None


def _make_fake_runner(captured_test_ids: list) -> callable:
    """Factory for a fake ``run_tests_for_mutant`` that records test_ids."""

    def fake_run(
        mutant,
        target_sources,
        module_to_file,
        test_ids=None,
        test_dir=None,
        **kwargs,
    ):
        captured_test_ids.append(test_ids)
        return MutantResult(
            mutant=mutant,
            killed=True,
            tests_run=1,
            killing_test="fake::test",
            time_seconds=0.01,
        )

    return fake_run


def describe_Engine_run_test_id_fallback():
    """Tests for line 183: if test_ids is None and test_node_ids is not None."""

    def it_uses_coverage_mapped_tests_not_session_fallback(tmp_path, monkeypatch):
        """Kills `and → or` and `is → is not` on line 183.

        When coverage maps a mutant line to specific tests, those tests
        should be used — NOT the session test_node_ids fallback.

        Mutant `and → or`: condition becomes ``test_ids is None or
        test_node_ids is not None``, which fires even when test_ids is
        already set by coverage.
        Mutant `is → is not`: condition becomes ``test_ids is not None
        and test_node_ids is not None``, which also fires when test_ids
        is already set.
        """
        from pytest_leela.engine import Engine
        target = tmp_path / "fb_cov.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        abs_target = os.path.abspath(str(target))
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        # Coverage maps every line to a specific test
        cov_map = CoverageMap()
        for lineno in range(1, 10):
            cov_map.add(abs_target, lineno, "tests/test_specific.py::test_mapped")

        session_tests = [
            "tests/test_all.py::test_one",
            "tests/test_all.py::test_two",
        ]
        captured: list[list[str] | None] = []

        with (
            patch("pytest_leela.engine.collect_coverage", return_value=cov_map),
            patch(
                "pytest_leela.engine.run_tests_for_mutant",
                side_effect=_make_fake_runner(captured),
            ),
            _skip_baseline(),
        ):
            engine = Engine(use_types=False, use_coverage=True)
            result = engine.run(
                [str(target)],
                test_node_ids=session_tests,
            )

        assert result.mutants_tested > 0
        for test_ids in captured:
            # Coverage found tests → use those, not the session fallback
            assert test_ids == ["tests/test_specific.py::test_mapped"]

    def it_falls_back_to_session_tests_when_no_coverage_match(tmp_path, monkeypatch):
        """Kills `is → is not` and `is not → is` on line 183.

        When coverage returns no match for a mutant line but
        test_node_ids is provided, the engine should fall back to
        session tests.

        Mutant `is → is not`: condition becomes ``test_ids is not None
        and test_node_ids is not None`` — first clause is False (test_ids
        is None from empty coverage), so fallback never fires.
        Mutant `is not → is`: condition becomes ``test_ids is None and
        test_node_ids is None`` — second clause is False (test_node_ids
        is provided), so fallback never fires.
        """
        from pytest_leela.engine import Engine
        target = tmp_path / "fb_no_cov.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        # Empty coverage map — no tests match any mutant line
        cov_map = CoverageMap()

        session_tests = [
            "tests/test_session.py::test_a",
            "tests/test_session.py::test_b",
        ]
        captured: list[list[str] | None] = []

        with (
            patch("pytest_leela.engine.collect_coverage", return_value=cov_map),
            patch(
                "pytest_leela.engine.run_tests_for_mutant",
                side_effect=_make_fake_runner(captured),
            ),
            _skip_baseline(),
        ):
            engine = Engine(use_types=False, use_coverage=True)
            result = engine.run(
                [str(target)],
                test_node_ids=session_tests,
            )

        assert result.mutants_tested > 0
        for test_ids in captured:
            # No coverage match → should fall back to session tests
            assert test_ids == session_tests

    def it_preserves_coverage_tests_when_no_session_tests_available(
        tmp_path, monkeypatch
    ):
        """Validates coverage-mapped tests survive when test_node_ids is None.

        Coverage returns specific tests, test_node_ids is None.
        Verify the coverage-mapped tests are passed to the runner
        without being overwritten by the fallback.
        """
        from pytest_leela.engine import Engine
        target = tmp_path / "fb_covonly.py"
        target.write_text("def add(a, b):\n    return a + b\n")
        abs_target = os.path.abspath(str(target))
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))

        # Coverage maps every line to a specific test
        cov_map = CoverageMap()
        for lineno in range(1, 10):
            cov_map.add(abs_target, lineno, "tests/test_cov.py::test_one")

        captured: list[list[str] | None] = []

        with (
            patch("pytest_leela.engine.collect_coverage", return_value=cov_map),
            patch(
                "pytest_leela.engine.run_tests_for_mutant",
                side_effect=_make_fake_runner(captured),
            ),
            _skip_baseline(),
        ):
            engine = Engine(use_types=False, use_coverage=True)
            # No session tests available
            result = engine.run([str(target)], test_node_ids=None)

        assert result.mutants_tested > 0
        for test_ids in captured:
            # Coverage found tests → use those, no fallback to overwrite
            assert test_ids == ["tests/test_cov.py::test_one"]


def _write_project(tmp_path, monkeypatch, name, test_body):
    target = tmp_path / f"{name}.py"
    target.write_text("def add(a, b):\n    return a + b\n")
    test_dir = tmp_path / f"{name}_tests"
    test_dir.mkdir()
    (test_dir / f"test_{name}.py").write_text(test_body)
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    return target, test_dir


def describe_Engine_run_baseline():
    """No mutant runs unless the selected tests pass with no mutation."""

    def it_aborts_when_a_test_fails_without_any_mutation(tmp_path, monkeypatch):
        from pytest_leela.engine import BaselineFailure, Engine
        target, test_dir = _write_project(
            tmp_path,
            monkeypatch,
            "bl_failing",
            "from bl_failing import add\n\n"
            "def test_add():\n"
            "    assert add(1, 2) == 3\n\n"
            "def test_broken_regardless():\n"
            "    assert False\n",
        )
        engine = Engine(use_types=False, use_coverage=False)

        with pytest.raises(BaselineFailure) as excinfo:
            engine.run([str(target)], test_dir=str(test_dir))

        assert str(excinfo.value) == (
            "tests do not pass with no mutation applied (failed: "
            "bl_failing_tests/test_bl_failing.py::test_broken_regardless); "
            "mutant results would be meaningless, so no mutants were run"
        )

    def it_aborts_when_the_unmutated_run_errors(tmp_path, monkeypatch):
        from pytest_leela.engine import BaselineFailure, Engine
        target, test_dir = _write_project(
            tmp_path,
            monkeypatch,
            "bl_collect",
            "import module_that_does_not_exist_anywhere\n\n"
            "def test_never_runs():\n"
            "    pass\n",
        )
        engine = Engine(use_types=False, use_coverage=False)

        with pytest.raises(BaselineFailure, match=r"\(pytest exited with INTERRUPTED"):
            engine.run([str(target)], test_dir=str(test_dir))

    def it_runs_mutants_when_the_baseline_is_clean(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        target, test_dir = _write_project(
            tmp_path,
            monkeypatch,
            "bl_clean",
            "from bl_clean import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        )
        engine = Engine(use_types=False, use_coverage=False)

        result = engine.run([str(target)], test_dir=str(test_dir))

        assert result.mutants_tested > 0
        assert result.killed == result.mutants_tested

    def it_skips_the_baseline_when_there_are_no_mutants(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        target = tmp_path / "bl_empty.py"
        target.write_text("X = None\n")
        monkeypatch.chdir(tmp_path)

        with patch.object(Engine, "_check_baseline") as mock_baseline:
            Engine(use_types=False, use_coverage=False).run([str(target)])

        mock_baseline.assert_not_called()


def describe_Engine_baseline_source_freshness():
    @pytest.mark.parametrize("changed_input", ["target", "helper", "test"])
    @pytest.mark.parametrize("selected", [False, True])
    def it_rejects_same_timestamp_edits_before_running_mutants(
        tmp_path, monkeypatch, changed_input, selected
    ):
        from pytest_leela.engine import BaselineFailure, Engine
        from pytest_leela.engine import run_tests_for_mutant

        monkeypatch.setattr(sys, "dont_write_bytecode", False)
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        target = tmp_path / "fresh_target.py"
        helper = tmp_path / "fresh_helper.py"
        target.write_text(
            "from fresh_helper import offset\n\n"
            "def add(a, b):\n    return a + b + offset()\n"
        )
        helper.write_text("def offset():\n    return 0\n")
        tests = tmp_path / "tests"
        tests.mkdir()
        test = tests / "test_fresh.py"
        test.write_text(
            "from fresh_target import add\n\n"
            "def test_add():\n    assert add(1, 2) == 3\n"
        )
        options = (
            {"test_node_ids": ["tests/test_fresh.py::test_add"]}
            if selected
            else {"test_dir": str(tests)}
        )
        if changed_input == "helper" and selected:
            # Keep one full Engine-to-Engine timestamp cache regression.
            first = Engine(use_types=False, use_coverage=False).run([str(target)], **options)
            assert first.mutants_tested > 0
        else:
            # Cache seeding uses real imports and pytest assertion rewriting,
            # but need not run a mutation campaign before the edit.
            seed = run_baseline(
                test_ids=options.get("test_node_ids"),
                test_dir=options.get("test_dir"),
                known_user_modules=frozenset(),
                scope=ProjectModuleScope(),
            )
            assert seed.error() is None
            assert not seed.failures()
        assert "fresh_target" not in sys.modules
        changed, old, new = {
            "target": (target, "a + b", "a - b"),
            "helper": (helper, "return 0", "return 1"),
            "test": (test, "== 3", "== 4"),
        }[changed_input]
        cache = Path(importlib.util.cache_from_source(str(changed)))
        if changed_input == "test":
            cache = next(cache.parent.glob("test_fresh.*-pytest-*.pyc"))
        raw = cache.read_bytes()
        (flags,) = struct.unpack("<I", raw[4:8])
        before = changed.stat()
        # Pytest's assertion rewriter can use checked-hash bytecode. Ordinary
        # imports and older pytest versions use timestamp and size instead.
        checked_hash = changed_input == "test" and flags == 0b11
        if checked_hash:
            assert raw[8:16] == importlib.util.source_hash(changed.read_bytes())
        else:
            assert flags == 0
            timestamp, size = struct.unpack("<II", raw[8:16])
            assert timestamp == int(before.st_mtime) & 0xFFFFFFFF
            assert size == before.st_size

        changed.write_text(changed.read_text().replace(old, new))
        os.utime(changed, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert changed.stat().st_size == before.st_size
        assert changed.stat().st_mtime_ns == before.st_mtime_ns
        if checked_hash:
            assert raw[8:16] != importlib.util.source_hash(changed.read_bytes())
        print(
            f"freshness input={changed_input} selected={selected} cache={cache} "
            f"flags={flags} size={before.st_size} mtime_ns={before.st_mtime_ns}"
        )
        with patch(
            "pytest_leela.engine.run_tests_for_mutant", wraps=run_tests_for_mutant
        ) as real_mutants:
            with pytest.raises(BaselineFailure, match="no mutants were run"):
                Engine(use_types=False, use_coverage=False).run([str(target)], **options)
            real_mutants.assert_not_called()
        print("freshness outcome=BaselineFailure real_mutant_calls=0")


def describe_Engine_check_baseline():
    def _clean_session():
        session = MagicMock()
        session.failures.return_value = []
        session.error.return_value = None
        return session

    def it_runs_the_sorted_union_of_all_mutants_tests_unmutated():
        from pytest_leela.engine import Engine
        scope = ProjectModuleScope("/p")
        with patch(
            "pytest_leela.engine.run_baseline", return_value=_clean_session()
        ) as mock_run:
            Engine._check_baseline(
                [["t::b", "t::a"], ["t::a", "t::c"]], "tests", frozenset({"m"}), scope
            )

        mock_run.assert_called_once_with(
            ["t::a", "t::b", "t::c"], "tests", frozenset({"m"}), scope, isolated=False
        )

    def it_runs_the_whole_test_dir_when_any_mutant_has_no_test_ids():
        from pytest_leela.engine import Engine
        with patch(
            "pytest_leela.engine.run_baseline", return_value=_clean_session()
        ) as mock_run:
            Engine._check_baseline(
                [["t::a"], None], "tests", frozenset(), ProjectModuleScope("/p")
            )

        assert mock_run.call_args.args[0] is None

    def it_names_every_failing_test_from_a_real_run(tmp_path, monkeypatch):
        """No ``-x``: both failures are reported, not just the first."""
        from pytest_leela.engine import BaselineFailure, Engine
        test_dir = tmp_path / "bl_two_tests"
        test_dir.mkdir()
        (test_dir / "test_bl_two.py").write_text(
            "def test_a_fails():\n    assert False\n\n"
            "def test_b_passes():\n    pass\n\n"
            "def test_c_fails():\n    assert False\n"
        )
        monkeypatch.chdir(tmp_path)

        with pytest.raises(BaselineFailure) as excinfo:
            Engine._check_baseline(
                [None], str(test_dir), frozenset(), ProjectModuleScope()
            )

        assert "(failed: bl_two_tests/test_bl_two.py::test_a_fails, " in str(
            excinfo.value
        )
        assert "bl_two_tests/test_bl_two.py::test_c_fails);" in str(excinfo.value)

    def it_reports_the_error_reason_from_a_real_run(tmp_path, monkeypatch):
        from pytest_leela.engine import BaselineFailure, Engine
        test_dir = tmp_path / "bl_empty_dir"
        test_dir.mkdir()
        monkeypatch.chdir(tmp_path)

        with pytest.raises(
            BaselineFailure, match=r"\(pytest exited with NO_TESTS_COLLECTED\);"
        ):
            Engine._check_baseline(
                [None], str(test_dir), frozenset(), ProjectModuleScope()
            )

    def it_returns_quietly_for_a_clean_real_run(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        test_dir = tmp_path / "bl_ok"
        test_dir.mkdir()
        (test_dir / "test_ok.py").write_text("def test_ok():\n    pass\n")
        monkeypatch.chdir(tmp_path)

        assert (
            Engine._check_baseline(
                [None], str(test_dir), frozenset(), ProjectModuleScope()
            )
            is None
        )

    def it_never_installs_an_import_hook(tmp_path, monkeypatch):
        """The baseline cannot mutate: no MutatingFinder is ever on meta_path."""
        from pytest_leela.engine import Engine
        test_dir = tmp_path / "bl_hook"
        test_dir.mkdir()
        (test_dir / "test_hook.py").write_text(
            "import sys\n\n"
            "def test_no_mutating_finder():\n"
            "    names = [type(f).__name__ for f in sys.meta_path]\n"
            "    assert 'MutatingFinder' not in names\n"
        )
        monkeypatch.chdir(tmp_path)
        with patch(
            "pytest_leela.runner.install_hook", side_effect=AssertionError
        ) as mock_install:
            Engine._check_baseline(
                [None], str(test_dir), frozenset(), ProjectModuleScope()
            )
        mock_install.assert_not_called()


def describe_Engine_tests_for():
    def _mutant(lineno=3):
        point = MutationPoint(
            file_path="/p/m.py",
            module_name="m",
            lineno=lineno,
            col_offset=0,
            node_type="BinOp",
            original_op="Add",
            inferred_type=None,
        )
        return Mutant(point=point, replacement_op="Sub", mutant_id=0)

    def it_returns_sorted_covering_tests():
        from pytest_leela.engine import Engine
        cov = CoverageMap()
        cov.add("/p/m.py", 3, "t::b")
        cov.add("/p/m.py", 3, "t::a")
        assert Engine._tests_for(_mutant(), cov, ["t::z"]) == ["t::a", "t::b"]

    def it_falls_back_to_session_tests_for_an_uncovered_line():
        from pytest_leela.engine import Engine
        assert Engine._tests_for(_mutant(), CoverageMap(), ["t::z"]) == ["t::z"]

    def it_falls_back_to_session_tests_without_a_coverage_map():
        from pytest_leela.engine import Engine
        assert Engine._tests_for(_mutant(), None, ["t::z"]) == ["t::z"]

    def it_returns_none_with_neither():
        from pytest_leela.engine import Engine
        assert Engine._tests_for(_mutant(), None, None) is None


def describe_Engine_run_scope():
    def it_builds_one_scope_and_hands_it_to_every_mutant(tmp_path, monkeypatch):
        from pytest_leela.engine import Engine
        target, test_dir = _write_project(
            tmp_path,
            monkeypatch,
            "one_scope",
            "from one_scope import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        )
        scopes = []
        real = ProjectModuleScope

        def counting_scope(*args, **kwargs):
            scope = real(*args, **kwargs)
            scopes.append(scope)
            return scope

        captured = []

        def fake_run(*args, **kwargs):
            captured.append(kwargs["scope"])
            return MutantResult(
                mutant=args[0],
                killed=True,
                tests_run=1,
                killing_test="t",
                time_seconds=0.0,
            )

        with (
            patch("pytest_leela.engine.ProjectModuleScope", side_effect=counting_scope),
            patch("pytest_leela.engine.run_tests_for_mutant", side_effect=fake_run),
        ):
            Engine(use_types=False, use_coverage=False).run(
                [str(target)], test_dir=str(test_dir)
            )

        # _clean_process_state builds its own scope for the temp dir.
        project_scopes = [s for s in scopes if s.cwd == str(tmp_path) + os.sep]
        assert len(project_scopes) == 1
        assert captured and all(s is project_scopes[0] for s in captured)
