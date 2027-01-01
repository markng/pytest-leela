"""A blocked test must not strand Leela's per-mutant runner.

The subprocess is only a watchdog for this regression, not the implementation
of the deadline. Both mutants must return through run_tests_for_mutant in the
same worker; killing that worker is a test FAILURE, never a timeout verdict.
"""

import json
import os
import signal
from pathlib import Path
import subprocess
import sys

import pytest


def describe_runner_deadline():
    @pytest.mark.skipif(not hasattr(signal, "setitimer"),
                        reason="interrupting deadline requires POSIX signals")
    def it_condition_wait_mutant_times_out_and_next_mutant_runs(pytester):
        # Reduced from cachetools mutation 64 (NotEq -> Eq, line 278). No
        # cachetools dependency: retain the condition wait and inverted predicate.
        pytester.makepyfile(
            deadline_target='''
                from pathlib import Path
                from threading import Condition

                def cached():
                    pending = False
                    condition = Condition()
                    with condition:
                        while pending != False:
                            Path("wait-entered").touch()
                            condition.wait()
                    return 7

                def increment(value):
                    return value + 1
            ''',
            test_deadline_subject='''
                from deadline_target import cached, increment

                def describe_subject():
                    def it_cached():
                        assert cached() == 7

                    def it_increment():
                        assert increment(1) == 2
            ''',
            test_runner_probe='''
                import json
                import multiprocessing
                from pathlib import Path

                from pytest_leela.ast_analysis import find_mutation_points
                from pytest_leela.models import Mutant
                from pytest_leela.runner import (
                    ProjectModuleScope, run_control, run_tests_for_mutant,
                )

                from pytest_leela.runner_evidence import evidence_stream, occurrence_scope

                def describe_probe():
                    def it_real_runner_deadline():
                        target = Path("deadline_target.py").resolve()
                        source = target.read_text()
                        points = find_mutation_points(source, str(target), "deadline_target")
                        comparison = next(p for p in points if p.original_op == "NotEq")
                        addition = next(p for p in points if p.original_op == "Add")
                        mutants = [Mutant(comparison, "Eq", 64), Mutant(addition, "Sub", 65)]
                        ids = [
                            "test_deadline_subject.py::describe_subject::it_cached",
                            "test_deadline_subject.py::describe_subject::it_increment",
                        ]
                        scope = ProjectModuleScope()
                        baseline = run_control(ids, None, frozenset(), scope)
                        assert baseline.error() is None
                        assert not baseline.failures()
                        assert baseline.collector.total == 2
                        records = []
                        progress = Path("progress.json")
                        progress.write_text(json.dumps({"baseline": "passed", "results": records}))
                        children_before = {p.pid for p in multiprocessing.active_children()}
                        for mutant, test_id in zip(mutants, ids):
                            with evidence_stream(f"attempt-{mutant.mutant_id}.jsonl"), occurrence_scope(mutant):
                                result = run_tests_for_mutant(
                                    mutant,
                                    {"deadline_target": source},
                                    {"deadline_target": str(target)},
                                    test_ids=[test_id],
                                    # Exercise the real 5s cooperative timer plus 1s interrupt grace.
                                    test_times={test_id: 0.01},
                                    scope=scope,
                                )
                            assert {p.pid for p in multiprocessing.active_children()} == children_before
                            records.append({
                                "id": mutant.mutant_id,
                                "status": result.status,
                                "killing_test": result.killing_test,
                                "error": result.error,
                                "tests_run": result.tests_run,
                            })
                            progress.write_text(json.dumps({"baseline": "passed", "results": records}))
            ''',
        )
        pytester.makeini("[pytest]")
        env = os.environ.copy()
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        env["PYTEST_PLUGINS"] = "pytest_describe.plugin"
        # Do not require an editable install or inherit unrelated pytest plugins.
        src = str(Path(__file__).resolve().parents[2] / "src")
        env["PYTHONPATH"] = os.pathsep.join([src, str(pytester.path)])
        command = [sys.executable, "-m", "pytest", "-q", "test_runner_probe.py"]
        try:
            completed = subprocess.run(
                command, cwd=pytester.path, env=env, capture_output=True,
                text=True, timeout=15,
            )
        except subprocess.TimeoutExpired:
            progress = pytester.path / "progress.json"
            evidence = progress.read_text() if progress.exists() else "no baseline result"
            entered = (pytester.path / "wait-entered").exists()
            pytest.fail(
                "Leela did not return a <timeout> verdict and run the next mutant "
                "within 15s (runner deadline is 5s). The watchdog killed the "
                f"wedged regression worker; wait-entered={entered}; {evidence}",
                pytrace=False,
            )
        assert completed.returncode == 0, completed.stdout + completed.stderr
        progress = json.loads((pytester.path / "progress.json").read_text())
        assert progress["baseline"] == "passed"
        assert (pytester.path / "wait-entered").exists(), "wedged mutation was not exercised"
        first, second = progress["results"]
        assert first["id"] == 64
        assert first["status"] == "killed"
        assert first["killing_test"] == "<timeout>"
        assert first["error"] is None
        assert second == {
            "id": 65, "status": "killed",
            "killing_test": "test_deadline_subject.py::describe_subject::it_increment",
            "error": None, "tests_run": 1,
        }
        attempt = json.loads((pytester.path / "attempt-64.jsonl").read_text())
        assert attempt["occurrence"]["mutant_id"] == 64
        assert attempt["runner_thread_is_main"] is True
        assert len(attempt["deadline_snapshot"]["stack"]) <= 32
        assert attempt["deadline_seconds"] == 5
        assert attempt["timed_out"] and attempt["first_killer"] is None
        assert attempt["deadline_snapshot"]["phase"] == "call"
        assert attempt["deadline_snapshot"]["nodeid"] == "test_deadline_subject.py::describe_subject::it_cached"
        assert any(frame[:2] == ["threading", "wait"] for frame in attempt["deadline_snapshot"]["stack"])
        assert attempt["watchdog"]["alarm-interrupt"]


    def it_interrupt_deadline_restores_handler_on_unrelated_exception():
        import threading
        from pytest_leela.runner import _interrupt_blocked_run

        if not hasattr(signal, "setitimer"):
            pytest.skip("requires POSIX signals")
        previous = signal.getsignal(signal.SIGALRM)
        event = threading.Event()
        with pytest.raises(AssertionError, match="ordinary assertion"):
            with _interrupt_blocked_run(5.0, event):
                assert signal.getitimer(signal.ITIMER_REAL)[0] > 0
                raise AssertionError("ordinary assertion")
        assert not event.is_set(), "an assertion must not be labelled a timeout"
        assert signal.getsignal(signal.SIGALRM) == previous
        assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)


    def it_interrupt_deadline_does_not_replace_callers_alarm():
        import threading
        from pytest_leela.runner import _interrupt_blocked_run

        if not hasattr(signal, "setitimer"):
            pytest.skip("requires POSIX signals")
        if signal.getitimer(signal.ITIMER_REAL) != (0.0, 0.0):
            pytest.skip("test needs an initially idle caller alarm")
        previous = signal.getsignal(signal.SIGALRM)
        event = threading.Event()

        def caller_handler(signum, frame):
            raise AssertionError("long caller alarm unexpectedly fired")

        signal.signal(signal.SIGALRM, caller_handler)
        signal.setitimer(signal.ITIMER_REAL, 60.0, 30.0)
        try:
            before = signal.getitimer(signal.ITIMER_REAL)[0]
            # Even exception cleanup must not cancel, re-arm or replace this alarm.
            with pytest.raises(AssertionError, match="ordinary assertion"):
                with _interrupt_blocked_run(5.0, event):
                    assert signal.getsignal(signal.SIGALRM) is caller_handler
                    remaining, interval = signal.getitimer(signal.ITIMER_REAL)
                    assert 50.0 < remaining <= before
                    assert interval == 30.0
                    raise AssertionError("ordinary assertion")
            remaining, interval = signal.getitimer(signal.ITIMER_REAL)
            assert 50.0 < remaining <= before
            assert interval == 30.0
            assert signal.getsignal(signal.SIGALRM) is caller_handler
            assert not event.is_set()
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            signal.signal(signal.SIGALRM, previous)


    def it_interrupt_deadline_allows_non_main_thread():
        import threading
        from pytest_leela.runner import _interrupt_blocked_run

        errors = []
        event = threading.Event()

        def run():
            try:
                with _interrupt_blocked_run(5.0, event):
                    errors.append("cooperative run completed")
            except RuntimeError as exc:
                errors.append(str(exc))

        worker = threading.Thread(target=run)
        worker.start()
        worker.join(2.0)
        assert not worker.is_alive()
        assert len(errors) == 1
        assert errors == ["cooperative run completed"]
        assert not event.is_set()


    @pytest.mark.parametrize("context", ["non_posix", "worker_thread", "caller_alarm"])
    @pytest.mark.parametrize("outcome", ["passed", "assertion", "system_exit", "timeout"])
    def it_fallback_keeps_cooperative_timer_and_verdicts(
        context, outcome, tmp_path, monkeypatch,
    ):
        """The timer only sets an event; a protocol boundary observes it.

        Fire it deterministically without sleeping. Real blocked-wait interruption
        is covered separately above, not promised for these fallback contexts.
        """
        import threading
        from types import SimpleNamespace
        from pytest_leela import runner
        from pytest_leela.ast_analysis import find_mutation_points
        from pytest_leela.models import Mutant

        source = "def add(a, b):\n    return a + b\n"
        target = tmp_path / "fallback_target.py"
        target.write_text(source)
        point = next(p for p in find_mutation_points(
            source, str(target), "fallback_target",
        ) if p.original_op == "Add")
        mutant = Mutant(point, "Sub", 57)
        test_id = "test_fallback.py::test_add"
        timers = []
        calls = []

        class Timer:
            def __init__(self, interval, callback):
                self.interval = interval
                self.callback = callback
                self.daemon = False
                self.started = False
                self.cancelled = False
                timers.append(self)

            def start(self):
                self.started = True

            def cancel(self):
                self.cancelled = True

        def pytest_main(args, plugins):
            calls.append(args)
            timer, = timers
            assert timer.interval == 7.0  # max(2 * 3 + 1, 5), unchanged
            assert timer.started and timer.daemon and not timer.cancelled
            plugin, = [p for p in plugins if isinstance(p, runner._TimeoutPlugin)]
            collector, = [p for p in plugins if isinstance(p, runner._ResultCollector)]
            assert not plugin.event.is_set()
            plugin.pytest_runtest_protocol(None, None)
            if outcome == "timeout":
                timer.callback()
                assert plugin.event.is_set()
                # Callback did not interrupt this function; the protocol does.
                plugin.pytest_runtest_protocol(None, None)
                pytest.fail("protocol must stop after the cooperative timer fires")
            if outcome == "system_exit":
                raise SystemExit("unrelated exit")
            collector.total = 1
            if outcome == "assertion":
                collector.failed.append(test_id)
                return 1
            collector.passed.append(test_id)
            return 0

        monkeypatch.setattr(runner.threading, "Timer", Timer)
        monkeypatch.setattr(runner.pytest, "main", pytest_main)
        if context == "non_posix":
            # No signal API exists here; even querying an alarm would fail.
            monkeypatch.setattr(runner, "signal", SimpleNamespace())
        previous = None
        if context == "caller_alarm":
            if not hasattr(signal, "setitimer"):
                pytest.skip("requires POSIX caller alarm")
            if signal.getitimer(signal.ITIMER_REAL) != (0.0, 0.0):
                pytest.skip("test needs an initially idle caller alarm")
            previous = signal.getsignal(signal.SIGALRM)
            signal.signal(signal.SIGALRM, signal.SIG_IGN)
            signal.setitimer(signal.ITIMER_REAL, 60.0, 30.0)

        results = []
        errors = []

        def run():
            try:
                results.append(runner.run_tests_for_mutant(
                    mutant, {"fallback_target": source},
                    {"fallback_target": str(target)},
                    test_ids=[test_id], test_times={test_id: 3.0},
                ))
            except BaseException as exc:
                errors.append(exc)

        try:
            if context == "worker_thread":
                worker = threading.Thread(target=run)
                worker.start()
                worker.join(2.0)
                assert not worker.is_alive()
            else:
                run()
            assert not errors
            assert len(calls) == 1, "fallback must actually enter pytest"
            timer, = timers
            assert timer.cancelled, "all exits must cancel the cooperative timer"
            result, = results
            if outcome == "system_exit":
                assert result.status == "error"
                assert "SystemExit: unrelated exit" in result.error
                assert result.killing_test is None
            else:
                assert result.error is None
                assert result.status == ("survived" if outcome == "passed" else "killed")
                assert result.killing_test == {
                    "passed": None, "assertion": test_id, "timeout": "<timeout>",
                }[outcome]
            if context == "caller_alarm":
                assert signal.getsignal(signal.SIGALRM) == signal.SIG_IGN
                remaining, interval = signal.getitimer(signal.ITIMER_REAL)
                assert 50.0 < remaining <= 60.0
                assert interval == 30.0
        finally:
            if context == "caller_alarm":
                signal.setitimer(signal.ITIMER_REAL, 0.0)
                signal.signal(signal.SIGALRM, previous)


    def it_fallback_delivers_callers_alarm_without_marking_timeout():
        import threading
        from pytest_leela.runner import _interrupt_blocked_run

        if not hasattr(signal, "setitimer"):
            pytest.skip("requires POSIX signals")
        if signal.getitimer(signal.ITIMER_REAL) != (0.0, 0.0):
            pytest.skip("test needs an initially idle caller alarm")
        previous = signal.getsignal(signal.SIGALRM)
        event = threading.Event()

        class CallerAlarm(Exception):
            pass

        def caller_handler(signum, frame):
            raise CallerAlarm("caller alarm fired")

        signal.signal(signal.SIGALRM, caller_handler)
        signal.setitimer(signal.ITIMER_REAL, 0.05)
        try:
            with pytest.raises(CallerAlarm, match="caller alarm fired"):
                with _interrupt_blocked_run(5.0, event):
                    # Bounded independently so a lost alarm fails, never hangs.
                    threading.Event().wait(1.0)
            assert not event.is_set(), "caller alarm is not a mutant timeout"
            assert signal.getsignal(signal.SIGALRM) is caller_handler
            assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            signal.signal(signal.SIGALRM, previous)


    def it_snapshot_uses_executing_worker_and_caps_stack(monkeypatch):
        import threading
        from pytest_leela import runner

        session = runner.InnerSession(None, ["test_worker"], None, runner.ProjectModuleScope())
        session.capture_evidence = True
        entered, release = threading.Event(), threading.Event()
        errors = []

        def worker_stack_marker(depth):
            if depth:
                return worker_stack_marker(depth - 1)
            entered.set()
            assert release.wait(3)
            return 0

        def run():
            try:
                session._run_pytest()
            except BaseException as exc:
                errors.append(exc)

        monkeypatch.setattr(runner.pytest, "main", lambda *a, **kw: worker_stack_marker(40))
        worker = threading.Thread(target=run)
        worker.start()
        try:
            assert entered.wait(3)
            session._deadline()
            assert session.timed_out.is_set()
            assert session.runner_thread_id == worker.ident
            assert session.runner_thread_is_main is False
            stack = session.deadline_snapshot["stack"]
            assert len(stack) == 32
            assert any(frame[:2] == [__name__, "worker_stack_marker"] for frame in stack)
            assert all(len(frame) == 3 and isinstance(frame[2], int) for frame in stack)
        finally:
            release.set()
            worker.join(3)
        assert not worker.is_alive()
        assert not errors


    @pytest.mark.parametrize("failure", [RuntimeError, SystemExit, KeyboardInterrupt])
    def it_observer_failure_cannot_replace_deadline_or_verdict(monkeypatch, failure):
        import threading
        from pytest_leela import runner, runner_evidence

        session = runner.InnerSession(None, ["test_observer"], None, runner.ProjectModuleScope())
        paths = []

        def broken(path):
            paths.append(path)
            if path == "timer-fired":
                assert session.timed_out.is_set()
            raise failure("observer failed")

        monkeypatch.setattr(session, "_observe_watchdog", broken)
        session._deadline()
        assert session.timed_out.is_set()
        with pytest.raises(SystemExit, match="leela: mutant timeout"):
            runner._TimeoutPlugin(session.timed_out, broken).pytest_runtest_protocol(None, None)
        event = threading.Event()
        if hasattr(signal, "setitimer") and signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0):
            previous = signal.getsignal(signal.SIGALRM)
            with pytest.raises(SystemExit, match="leela: mutant timeout"):
                with runner._interrupt_blocked_run(5, event, broken):
                    signal.getsignal(signal.SIGALRM)(signal.SIGALRM, None)
            assert event.is_set()
            assert signal.getsignal(signal.SIGALRM) == previous
            assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)
        with pytest.raises(ValueError, match="original verdict"):
            with runner._interrupt_blocked_run(None, event, broken):
                raise ValueError("original verdict")
        monkeypatch.setattr(session, "_evict", lambda: None)
        monkeypatch.setattr(session, "_run_pytest", lambda: None)
        monkeypatch.setattr(runner_evidence, "write_attempt", lambda session: broken("write"))
        assert session.run() is session
        assert session.crash is None
        assert "timer-fired" in paths and "protocol-abort" in paths
