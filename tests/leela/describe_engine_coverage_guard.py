"""Fast coverage-switch companion; no collector or nested pytest sessions."""

import importlib
from unittest.mock import Mock

import pytest

from pytest_leela.models import CoverageMap


@pytest.fixture
def coverage_run(tmp_path, monkeypatch):
    engine = importlib.import_module("pytest_leela.engine")
    # Exercise Engine.run, including its real coverage decision and result,
    # without process cleanup, bytecode work, or any mutation test sessions.
    monkeypatch.setattr(engine, "_clean_process_state", lambda: None)
    monkeypatch.setattr(engine, "_prepare_source_bytecode", lambda *_: None)
    monkeypatch.setattr(engine, "precompute_user_modules", lambda *_: frozenset())
    monkeypatch.setattr(
        engine, "run_baseline", Mock(side_effect=AssertionError("unexpected baseline"))
    )
    monkeypatch.setattr(
        engine, "run_tests_for_mutant",
        Mock(side_effect=AssertionError("unexpected mutant session")),
    )
    # A real, mutation-free source keeps this about coverage orchestration.
    target = tmp_path / "coverage_guard_target.py"
    target.write_text("pass\n")
    targets = [str(target)]
    test_dir = str(tmp_path / "tests")
    node_ids = ["tests/test_target.py::test_target"]
    collected = CoverageMap()
    collector = Mock(return_value=collected)
    monkeypatch.setattr(engine, "collect_coverage", collector)

    def run(*, enabled=True, prebuilt=None):
        result = engine.Engine(use_types=False, use_coverage=enabled).run(
            targets, test_dir=test_dir, test_node_ids=node_ids,
            pre_coverage_map=prebuilt,
        )
        assert result.total_mutants == 0
        assert result.results == []
        return result

    return run, collector, collected, targets, test_dir, node_ids


def describe_engine_coverage_guard():
    def it_collects_when_enabled_without_a_supplied_map(coverage_run):
        run, collector, collected, targets, test_dir, node_ids = coverage_run

        result = run()

        collector.assert_called_once_with(targets, test_dir, test_node_ids=node_ids)
        assert result.coverage_map is collected

    @pytest.mark.parametrize("enabled", [True, False])
    def it_reuses_a_prebuilt_map_without_collection(coverage_run, enabled):
        run, collector, *_ = coverage_run
        prebuilt = CoverageMap()

        result = run(enabled=enabled, prebuilt=prebuilt)

        collector.assert_not_called()
        assert result.coverage_map is prebuilt

    def it_never_collects_when_disabled_without_a_map(coverage_run):
        run, collector, *_ = coverage_run

        result = run(enabled=False)

        collector.assert_not_called()
        assert result.coverage_map is None
