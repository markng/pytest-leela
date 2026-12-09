"""Focused lifecycle tests; no target replay or broad suite."""
import json
import time

import pytest

from scripts.baseline_observer import Observer


def describe_baseline_observer():
    @pytest.mark.parametrize('interval,duration', [(0, 1), (-1, 1), (float('nan'), 1),
                                                  (1, float('inf')), (1, 0)])
    def it_rejects_nonfinite_or_nonpositive_bounds(tmp_path, interval, duration):
        path = tmp_path / 'stacks'
        with pytest.raises(ValueError, match='finite and positive'):
            Observer(path, interval, duration)
        assert not path.exists()

    def it_stops_at_its_deadline_and_emits_only_frame_metadata(tmp_path):
        path = tmp_path / 'stacks'
        observer = Observer(path, 0.01, 0.08)
        observer.start()
        observer.thread.join(timeout=2)
        assert not observer.thread.is_alive()
        before = path.read_bytes()
        time.sleep(0.03)
        assert path.read_bytes() == before
        observer.close()
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert rows[-2]['event'] == 'observer-deadline'
        assert rows[-1]['event'] == 'observer-stop'
        frames = [f for row in rows if row['event'] == 'main-thread-stack' for f in row['frames']]
        assert frames
        assert all(set(f) == {'file', 'line', 'function'} for f in frames)


def describe_reentrant_evidence_isolation():
    def it_runs_the_two_unchanged_regressions_with_an_outer_writer(tmp_path):
        import subprocess
        import sys
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        code = '''
import pytest
import json
from pathlib import Path
from scripts.baseline_observer import Observer, install
from pytest_leela import engine
from pytest_leela.runner import ProjectModuleScope
from pytest_leela.runner_evidence import evidence_stream, enabled
class Config:
    pluginmanager = pytest.PytestPluginManager()
    cleanups = []
    def add_cleanup(self, callback): self.cleanups.append(callback)
config = Config()
observer = Observer(PATH + '.stacks', 1, 120)
observer.start()
install(config, observer)
try:
    with evidence_stream(PATH):
        session = engine.run_baseline(IDS, None, frozenset(), ProjectModuleScope())
        assert enabled(), 'outer writer not restored'
        assert session.exit_code == 0, (session.collector.failed, session.crash)
        from pytest_leela.models import MutationPoint, Mutant
        from pytest_leela.runner import run_tests_for_mutant
        from pytest_leela.runner_evidence import occurrence_scope
        subject = Path(PATH + '.py')
        subject.write_text('value = 1 + 2\\n')
        mutant = Mutant(MutationPoint(str(subject), 'unimported_subject', 1, 8, 'BinOp', 'Add', None), 'Sub', 424)
        with occurrence_scope(mutant):
            result = run_tests_for_mutant(mutant, {'unimported_subject': subject.read_text()},
                {'unimported_subject': str(subject)}, test_ids=IDS,
                test_times={node: 0.01 for node in IDS}, known_user_modules=frozenset(),
                scope=ProjectModuleScope())
        assert not result.killed and result.error is None, result
    attempts = [json.loads(line) for line in Path(PATH).read_text().splitlines()]
    assert len(attempts) == 1, attempts
    assert attempts[0]['occurrence']['mutant_id'] == 424
    assert attempts[0]['selected_test_ids'] == IDS
    assert attempts[0]['deadline_seconds'] == 5
finally:
    for callback in reversed(config.cleanups): callback()
    observer.close()
'''
        ids = [
            'tests/leela/describe_runner.py::describe_run_tests_for_mutant_timeout::it_reports_no_tests_run_when_the_timeout_escapes_as_a_crash',
            'tests/leela/test_runner_evidence.py::test_evidence_stream_is_exclusive_and_scope_is_reset',
        ]
        result = subprocess.run([sys.executable, '-c',
            f'PATH={str(tmp_path / "attempts")!r}\nIDS={ids!r}\n' + code],
            cwd=root, text=True, capture_output=True)
        assert result.returncode == 0, result.stdout + result.stderr

    def it_observes_the_actual_worker_session_without_leaking_its_context(tmp_path, monkeypatch):
        import threading
        from types import SimpleNamespace
        from scripts.baseline_observer import install
        from pytest_leela import engine, runner
        from pytest_leela.models import Mutant, MutationPoint
        from pytest_leela.runner_evidence import evidence_stream, occurrence_scope, enabled, write_attempt
        observer = Observer(tmp_path / 'stacks', 1, 120)
        config = SimpleNamespace(pluginmanager=pytest.PytestPluginManager(), add_cleanup=lambda f: cleanups.append(f))
        cleanups, errors = [], []
        original_baseline, original_run = engine.run_baseline, runner.InnerSession._run_pytest
        mutant = Mutant(MutationPoint('subject.py', 'subject', 1, 0, 'BinOp', 'Add', None), 'Sub', 424)

        def main(args, plugins):
            assert pytest.main is main
            assert not enabled()
            assert any(isinstance(p, runner._RunnerPhasePlugin) for p in plugins)
            collector = plugins[0]
            collector.phase, collector.last_nodeid = 'call', 'test.py::it_works'
            observer.snapshot()
            return 0

        monkeypatch.setattr(pytest, 'main', main)
        install(config, observer)

        def worker():
            try:
                with evidence_stream(str(tmp_path / 'attempts')), occurrence_scope(mutant):
                    session = runner.InnerSession(None, ['test.py::it_works'], None, runner.ProjectModuleScope())
                    session.finder = object()  # _run_pytest only; no import-hook installation
                    session._run_pytest()
                    assert enabled()
                    write_attempt(session)
            except BaseException as exc:
                errors.append(exc)

        try:
            thread = threading.Thread(target=worker)
            thread.start()
            thread.join(timeout=10)
            assert not thread.is_alive()
            assert not errors
            assert pytest.main is main
        finally:
            for cleanup in reversed(cleanups): cleanup()
            observer.stream.close()
        assert engine.run_baseline is original_baseline
        assert runner.InnerSession._run_pytest is original_run
        snapshots = [json.loads(line) for line in (tmp_path / 'stacks').read_text().splitlines()]
        actual = next(row for row in snapshots if row['event'] == 'runner-thread-stack')
        assert actual['thread_id'] == thread.ident and not actual['is_main']
        assert actual['phase'] == 'call' and actual['node'] == 'test.py::it_works'
        assert actual['mutated'] and any(f['function'] == 'main' for f in actual['frames'])
        attempt = json.loads((tmp_path / 'attempts').read_text())
        assert attempt['occurrence']['mutant_id'] == 424
        assert attempt['runner_thread_id'] == thread.ident
        assert attempt['mutated'] and attempt['phase'] == 'call'


def describe_observer_event_sink_membership():
    def it_does_not_attribute_diagnostic_isolation_to_nested_runner_tests(tmp_path):
        """Real non-idempotent registration stays observed, not skipped/reset."""
        import subprocess
        import sys
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        negative = [
            'tests/leela/describe_engine.py::describe_Engine_run::it_finds_and_kills_mutants_in_a_tiny_module',
            'tests/leela/describe_runner.py::describe_same_failure_evidence::it_errors_on_non_idempotent_registration_after_an_engine_baseline',
        ]
        positive = 'tests/leela/describe_mutant_events.py::describe_mutant_events::it_closes_the_stream_when_the_run_fails'
        code = '''
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from scripts.baseline_observer import Observer, install
from pytest_leela.coverage_tracker import CoveragePlugin
from pytest_leela import mutant_events, engine, runner
sink = str(Path(mutant_events.__file__).resolve())
coverage = CoveragePlugin({sink})
cleanups = []
observer = Observer(OUTPUT + '.stacks', 1, 120)
config = SimpleNamespace(pluginmanager=pytest.PytestPluginManager(), add_cleanup=cleanups.append)
original = (engine.run_baseline, runner.InnerSession._run_pytest, pytest.main)
if OBSERVED:
    install(config, observer)
try:
    status = pytest.main(['-q', '-p', 'no:leela', '--override-ini=addopts=', *IDS], plugins=[coverage])
    assert status == 0, status
finally:
    for cleanup in reversed(cleanups): cleanup()
    observer.stream.close()
assert (engine.run_baseline, runner.InnerSession._run_pytest, pytest.main) == original
Path(OUTPUT).write_text(json.dumps(sorted(coverage.coverage_map.tests_for(sink, 19))))
'''
        memberships = []
        for observed in (False, True):
            output = tmp_path / str(observed)
            result = subprocess.run([sys.executable, '-c',
                f'OUTPUT={str(output)!r}\nOBSERVED={observed!r}\nIDS={negative + [positive]!r}\n' + code],
                cwd=root, text=True, capture_output=True, timeout=90)
            assert result.returncode == 0, result.stdout + result.stderr
            memberships.append(json.loads(output.read_text()))
            if observed:
                rows = [json.loads(line) for line in Path(str(output) + '.stacks').read_text().splitlines()]
                # Non-idempotent test must really traverse the observed baseline.
                assert sum(row['event'] == 'baseline-start' for row in rows) >= 2
        assert memberships[0] == [positive]
        assert memberships[1] == memberships[0], memberships

    def it_restores_the_writer_on_nested_exception_without_opening_or_closing_a_sink(tmp_path, monkeypatch):
        from scripts.baseline_observer import _without_evidence
        from pytest_leela import runner_evidence
        path = tmp_path / 'attempts'
        with runner_evidence.evidence_stream(str(path)):
            writer = runner_evidence._stream.get()
            def forbidden(*args, **kwargs):
                raise AssertionError('diagnostic isolation entered the event sink')
            monkeypatch.setattr(runner_evidence, 'open_mutant_events', forbidden)
            with pytest.raises(RuntimeError, match='nested failure'):
                with _without_evidence():
                    assert not runner_evidence.enabled()
                    with _without_evidence():
                        assert not runner_evidence.enabled()
                    assert not runner_evidence.enabled()
                    raise RuntimeError('nested failure')
            assert runner_evidence._stream.get() is writer
            assert not writer.closed
        assert writer.closed
        assert not runner_evidence.enabled()
