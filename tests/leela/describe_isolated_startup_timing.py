"""Measured cold-start headroom without borrowing selected-suite runtime."""

import contextlib
import sys
import types
import importlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def describe_isolated_startup_timing():
    def it_measures_only_through_the_first_call_including_fixture_setup(monkeypatch):
        runner = importlib.import_module("pytest_leela.runner")
        clock = Mock(side_effect=[12.0, 900.0])
        monkeypatch.setattr(runner.time, "monotonic", clock)
        collector = runner._ResultCollector()
        collector.started_at = 2.0
        collector.pytest_runtest_call(None)
        collector.pytest_runtest_call(None)
        assert collector.startup_seconds == 10.0
        assert clock.call_count == 1

    @pytest.mark.parametrize("isolated, expected", [(True, 10.0), (False, None)])
    def it_uses_startup_not_full_baseline_elapsed(monkeypatch, isolated, expected):
        engine = importlib.import_module("pytest_leela.engine")
        baseline = SimpleNamespace(
            elapsed=900.0, collector=SimpleNamespace(startup_seconds=10.0),
            failures=lambda: [], error=lambda: None,
        )
        run = Mock(return_value=baseline)
        monkeypatch.setattr(engine, "run_baseline", run)
        scope = engine.ProjectModuleScope()
        measured = engine.Engine._check_baseline(
            [["b", "a"], ["a"]], None, frozenset(), scope, isolated
        )
        assert measured == expected
        run.assert_called_once_with(
            ["a", "b"], None, frozenset(), scope, isolated=isolated
        )

    @pytest.mark.parametrize(
        "allowance, call_time, expected",
        [(0.0, 0.01, 5.0), (20.0, 0.01, 25.0), (20.0, 4.0, 29.0)],
    )
    def it_keeps_a_bounded_timer_during_startup(
        monkeypatch, allowance, call_time, expected
    ):
        runner = importlib.import_module("pytest_leela.runner")
        timers = []

        def timer(seconds, callback):
            result = Mock(seconds=seconds, callback=callback)
            timers.append(result)
            return result

        deadlines = []

        @contextlib.contextmanager
        def interrupt(seconds, event):
            deadlines.append(seconds)
            yield

        monkeypatch.setattr(runner.threading, "Timer", timer)
        monkeypatch.setattr(runner, "_interrupt_blocked_run", interrupt)

        def main(args, plugins):
            # Deadline is armed before Django/plugin startup begins.
            assert timers[0].start.called
            assert any(isinstance(p, runner._TimeoutPlugin) for p in plugins)
            return 0

        monkeypatch.setattr(runner.pytest, "main", main)
        session = runner.InnerSession(
            None, ["selected"], None, runner.ProjectModuleScope(),
            test_times={"selected": call_time}, startup_allowance=allowance,
        )
        session._run_pytest()
        assert timers[0].seconds == expected
        assert deadlines == [expected]
        timers[0].cancel.assert_called_once()
        timers[0].callback()
        assert session.timed_out.is_set()

    def it_passes_only_isolated_baseline_headroom_from_the_engine(tmp_path, monkeypatch):
        engine = importlib.import_module("pytest_leela.engine")
        from pytest_leela.models import MutantResult

        target = tmp_path / "timing_subject.py"
        target.write_text("value = 2 + 1\n")
        monkeypatch.setattr(engine, "_clean_process_state", lambda: None)
        monkeypatch.setattr(engine, "_prepare_source_bytecode", lambda *_: None)
        monkeypatch.setattr(engine, "precompute_user_modules", lambda *_: frozenset())
        monkeypatch.setattr(engine, "_module_name_from_path", lambda _: "timing_subject")
        monkeypatch.setattr(
            engine, "_django_registry_module_names", lambda: frozenset({"timing_subject"})
        )
        monkeypatch.setattr(engine, "run_baseline", Mock(return_value=SimpleNamespace(
            elapsed=900.0, collector=SimpleNamespace(startup_seconds=10.0),
            failures=lambda: [], error=lambda: None,
        )))

        def trial(mutant, *args, **kwargs):
            assert kwargs["startup_allowance"] == 20.0
            return MutantResult(
                mutant=mutant, killed=False, tests_run=1,
                killing_test=None, time_seconds=0.01,
            )

        run = Mock(side_effect=trial)
        monkeypatch.setattr(engine, "run_tests_for_mutant", run)
        engine.Engine(use_types=False, use_coverage=False).run(
            [str(target)], test_node_ids=["selected"]
        )
        assert run.called

    @pytest.mark.parametrize("isolated", [False, True])
    def it_preserves_confirmation_allowance_and_untimed_control_ordering(
        tmp_path, monkeypatch, isolated
    ):
        runner = importlib.import_module("pytest_leela.runner")
        from pytest_leela.ast_analysis import find_mutation_points
        from pytest_leela.models import Mutant

        source = "value = 2 + 1\n"
        path = str(tmp_path / "timing_subject.py")
        point = next(p for p in find_mutation_points(source, path, "timing_subject")
                     if p.original_op == "Add")
        mutant = Mutant(point, "Sub", 0)
        monkeypatch.setattr(
            runner, "_django_registry_module_names",
            lambda: frozenset({"timing_subject"}) if isolated else frozenset(),
        )
        monkeypatch.setitem(sys.modules, "timing_subject", types.ModuleType("timing_subject"))
        sessions = []

        def run(session):
            sessions.append(session)
            assert session.optimize_order
            assert session.preferred_test == "selected"
            assert session.ordering_times == {"selected": 0.01}
            if session.finder is not None:
                session.collector.errors = ["selected"]
                evidence = runner._FailureEvidence("setup", "selected", ("same",), "failure")
                session.collector.failure_evidence[("setup", "selected")] = evidence
                runner.remove_hook(session.finder)
            else:
                session.collector.total = 1
            return session

        monkeypatch.setattr(runner.InnerSession, "run", run)
        monkeypatch.setattr(runner.InnerSession, "run_isolated", run)
        result = runner.run_tests_for_mutant(
            mutant, {"timing_subject": source}, {"timing_subject": path},
            test_ids=["selected"], known_user_modules=frozenset(),
            test_times={"selected": 0.01}, startup_allowance=20.0,
            optimize_order=True, preferred_test="selected",
        )
        assert result.status == "killed"
        assert result.killing_test == "selected"
        assert len(sessions) == 3
        assert [s.startup_allowance for s in sessions] == (
            [20.0, 0.0, 20.0] if isolated else [0.0, 0.0, 0.0]
        )
        assert sessions[1].test_times is None  # clean control remains untimed
