"""Opt-in metadata-only observer, independent of faulthandler timers."""
from __future__ import annotations

from contextlib import contextmanager
import json
import io
from dataclasses import asdict
import math
from pathlib import Path
import runpy
import sys
import threading
import time

import pytest


@contextmanager
def _without_evidence():
    """Clear only the inherited writer; do not enter the target event sink.

    This branch diagnostic deliberately uses the pinned runner's ContextVar.
    evidence_stream(None) also opens open_mutant_events(None): under outer
    coverage that falsely attributes the sink's guard to every nested runner
    test. We neither own nor close the inherited stream here.
    """
    from pytest_leela.runner_evidence import _stream

    token = _stream.set(None)
    try:
        yield
    finally:
        _stream.reset(token)


class Observer:
    def __init__(self, path, interval, duration):
        if not all(math.isfinite(v) and v > 0 for v in (interval, duration)):
            raise ValueError('observer interval and duration must be finite and positive')
        self.stream = Path(path).open('x')
        self.interval = interval
        self.deadline = time.monotonic() + duration
        self.started = time.monotonic()
        self.main_id = threading.main_thread().ident
        self.runner = None
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._sample, daemon=True)

    def record(self, event, **fields):
        # Never inspect locals, source lines, exception text or environment.
        with self.lock:
            self.stream.write(json.dumps(dict(event=event, elapsed=time.monotonic() - self.started,
                                              **fields)) + '\n')
            self.stream.flush()

    def snapshot(self):
        frame = sys._current_frames().get(self.main_id)
        frames = []
        try:
            while frame is not None:
                frames.append(dict(file=frame.f_code.co_filename, line=frame.f_lineno,
                                   function=frame.f_code.co_name))
                frame = frame.f_back
        finally:
            del frame
        self.record('main-thread-stack', frames=frames)
        runner = self.runner
        if runner is not None:
            session, thread_id = runner
            frame = sys._current_frames().get(thread_id)
            frames = []
            try:
                while frame is not None:
                    frames.append(dict(file=frame.f_code.co_filename, line=frame.f_lineno,
                                       function=frame.f_code.co_name))
                    frame = frame.f_back
            finally:
                del frame
            self.record('runner-thread-stack', thread_id=thread_id,
                        is_main=thread_id == self.main_id,
                        phase=session.collector.phase, node=session.collector.last_nodeid,
                        mutated=session.finder is not None, frames=frames)

    def _sample(self):
        while not self.stop.wait(min(self.interval, max(0, self.deadline - time.monotonic()))):
            if time.monotonic() >= self.deadline:
                self.record('observer-deadline')
                return
            self.snapshot()

    def start(self):
        self.record('observer-start', interval=self.interval)
        self.snapshot()
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join()
        self.record('observer-stop')
        self.stream.close()


class Progress:
    def __init__(self, observer, stage):
        self.observer = observer
        self.stage = stage

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item, nextitem):
        self.observer.record('node-start', stage=self.stage, node=item.nodeid)
        try:
            return (yield)
        finally:
            self.observer.record('node-end', stage=self.stage, node=item.nodeid)

    def pytest_runtest_logreport(self, report):
        self.observer.record('node-report', stage=self.stage, node=report.nodeid,
                             phase=report.when, outcome=report.outcome)


def install(config, observer):
    """Observe the real baseline without changing arguments, results or selection."""
    from pytest_leela import engine, runner

    # Retain this module object across target cleanup/reimports. Its ContextVars
    # are not necessarily those owned by a later sys.modules entry.
    from pytest_leela import runner_evidence as evidence

    original_session_run = runner.InnerSession.run
    original_mutant_run = engine.run_tests_for_mutant
    occurrence = None

    def mutant_run(mutant, *args, **kwargs):
        nonlocal occurrence
        if observer.runner is not None or occurrence is not None:
            return original_mutant_run(mutant, *args, **kwargs)
        occurrence = {"identity": asdict(mutant), "attempt": 0}
        try:
            return original_mutant_run(mutant, *args, **kwargs)
        finally:
            occurrence = None

    def session_run(session):
        current = occurrence or evidence._occurrence.get()
        if observer.runner is not None or current is None:
            return original_session_run(session)
        # Independent diagnostic counter: never increment the library scope.
        current = dict(current) if occurrence is None else current
        current["attempt"] += 1
        attempt_number = current["attempt"]
        ids = list(session.test_ids or [])
        times = session.test_times
        values = {node: times.get(node, 1.0) for node in ids} if times is not None else None
        session.capture_evidence = True
        original_watchdog = session._observe_watchdog
        armed = None
        alarm_armed = None

        def watchdog(path):
            nonlocal armed, alarm_armed
            original_watchdog(path)
            if path == "timer-armed":
                armed = time.monotonic()
            if path == "alarm-armed":
                alarm_armed = time.monotonic()
            if path in ("alarm-interrupt", "timer-fired"):
                # Flush at the deadline, not just after possibly blocked cleanup.
                observer.record("runner-deadline", occurrence=current["identity"],
                    attempt=attempt_number, path=path, monotonic=time.monotonic(),
                    armed_monotonic=armed, deadline_seconds=session.timeout_seconds,
                    nominal_cooperative_deadline_monotonic=(armed + session.timeout_seconds
                        if armed is not None and session.timeout_seconds is not None else None),
                    alarm_armed_monotonic=alarm_armed,
                    hard_interrupt_seconds=(session.timeout_seconds + 1.0
                        if alarm_armed is not None else None),
                    selected_sum_seconds=sum(values.values()) if values is not None else None,
                    snapshot=session.deadline_snapshot)

        session._observe_watchdog = watchdog
        try:
            return original_session_run(session)
        finally:
            # Use the existing schema, but a private buffer and copied scope.
            # No sink open/close, imported-module dependence or duplicate writes
            # to the library sidecar. Serialization happens outside selected tests.
            session._observe_watchdog = original_watchdog
            buffer = io.StringIO()
            token = evidence._stream.set(buffer)
            scope_token = evidence._occurrence.set({"identity": current["identity"], "attempt": attempt_number - 1})
            try:
                evidence.write_attempt(session)
            finally:
                evidence._occurrence.reset(scope_token)
                evidence._stream.reset(token)
            record = json.loads(buffer.getvalue())
            record["deadline_input"] = dict(
                formula="max(2 * selected_sum_seconds + 1.0, 5.0)",
                selected_times=values,
                missing_nodes=[node for node in ids if times is not None and node not in times],
                selected_sum_seconds=sum(values.values()) if values is not None else None)
            observer.record("runner-attempt", record=record)

    original = engine.run_baseline
    original_run = runner.InnerSession._run_pytest
    config.pluginmanager.register(Progress(observer, 'initial'), 'host-observer-progress')

    def baseline(*args, **kwargs):
        observer.record('baseline-start')
        try:
            # The outer plugin opens its sidecar before Engine.run. Baseline
            # tests must see the ordinary default context, including plugin
            # ordering and nested evidence-stream reset semantics.
            with _without_evidence():
                return original(*args, **kwargs)
        finally:
            observer.record('baseline-end')

    def observed_run(session):
        if observer.runner is not None:
            return original_run(session)
        main = pytest.main
        previous_runner = observer.runner
        observer.runner = (session, threading.get_ident())

        def observed_main(*args, **kwargs):
            # Only the actual runner gets progress hooks. Restore pytest.main
            # before executing tests: their re-entrant calls/mocks stay normal.
            pytest.main = main
            kwargs['plugins'] = [*(kwargs.get('plugins') or []),
                                 Progress(observer, 'mutant' if session.finder else 'baseline')]
            # capture_evidence and the phase plugin were set on the actual
            # session already. Do not leak its stream into tests it executes.
            with _without_evidence():
                return main(*args, **kwargs)

        pytest.main = observed_main
        try:
            return original_run(session)
        finally:
            pytest.main = main
            observer.runner = previous_runner

    engine.run_tests_for_mutant = mutant_run
    runner.InnerSession.run = session_run
    config.add_cleanup(lambda: setattr(engine, "run_tests_for_mutant", original_mutant_run))
    config.add_cleanup(lambda: setattr(runner.InnerSession, "run", original_session_run))
    engine.run_baseline = baseline
    runner.InnerSession._run_pytest = observed_run
    config.add_cleanup(lambda: setattr(engine, 'run_baseline', original))
    config.add_cleanup(lambda: setattr(runner.InnerSession, '_run_pytest', original_run))


active = None


def launch():
    global active
    path, interval, duration = sys.argv[1:4]
    del sys.argv[1:4]
    active = Observer(path, float(interval), float(duration))
    active.start()
    try:
        runpy.run_module('pytest', run_name='__main__')
    finally:
        active.close()
