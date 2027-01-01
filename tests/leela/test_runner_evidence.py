"""Private diagnostics must not redefine scoring or lose occurrence identity."""
import json
from types import SimpleNamespace

import pytest

from pytest_leela.models import Mutant, MutationPoint
from pytest_leela.runner import InnerSession, ProjectModuleScope
from pytest_leela.runner_evidence import evidence_stream, occurrence_scope, write_attempt


def describe_runner_evidence():
    @pytest.mark.parametrize('phase', ['collection', 'setup', 'call', 'teardown', 'session-teardown'])
    @pytest.mark.parametrize('prior_kill', [False, True])
    def it_deadline_snapshot_keeps_phase_prior_kill_and_occurrence(tmp_path, phase, prior_kill):
        point = MutationPoint('/project/subject.py', 'subject', 7, 3, 'BinOp', 'Add', None)
        # Same mutation site, distinct occurrences: never correlate by site alone.
        mutants = [Mutant(point, 'Sub', i) for i in (423, 980)]
        path = tmp_path / 'runner.jsonl'
        with evidence_stream(str(path)):
            for mutant in mutants:
                with occurrence_scope(mutant):
                    session = InnerSession(None, ['test.py::first', 'test.py::last'], None, ProjectModuleScope())
                    session.timeout_seconds = 40
                    collector = session.collector
                    if prior_kill:
                        collector.pytest_runtest_logreport(SimpleNamespace(
                            when='call', nodeid='test.py::first', passed=False,
                            failed=True, longreprtext='assertion',
                        ))
                    collector.phase, collector.last_nodeid = phase, 'test.py::last'
                    session._deadline()
                    collector.pytest_runtest_logreport(SimpleNamespace(
                        when='call', nodeid='test.py::last', passed=False,
                        failed=True, longreprtext='SystemExit: timeout',
                    ))
                    session._observe_watchdog('alarm-interrupt')
                    result = session.result_for(mutant)
                    assert result.reporting_status == ('killed' if prior_kill else 'timeout')
                    assert result.killing_test == ('test.py::first' if prior_kill else '<timeout>')
                    assert result.verified_killing_test is None
                    collector.phase = 'finished'
                    write_attempt(session)
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert [row['occurrence']['mutant_id'] for row in rows] == [423, 980]
        for row in rows:
            assert row['deadline_snapshot']['phase'] == phase
            assert row['deadline_snapshot']['nodeid'] == 'test.py::last'
            assert row['deadline_snapshot']['first_killer'] == ('test.py::first' if prior_kill else None)
            assert row['first_killer'] == row['deadline_snapshot']['first_killer']
            assert row['timed_out'] and row['deadline_seconds'] == 40
            assert row['watchdog'] == {'timer-fired': True, 'alarm-interrupt': True}


    def it_evidence_stream_is_exclusive_and_scope_is_reset(tmp_path):
        from pytest_leela.mutant_events import MutantEventsError
        path = tmp_path / 'runner.jsonl'
        with evidence_stream(str(path)):
            pass
        with pytest.raises(MutantEventsError):
            with evidence_stream(str(path)):
                pass
        write_attempt(object())
        assert path.read_bytes() == b''


    def it_verification_only_serial_keeps_live_times(tmp_path):
        from pytest_leela.shard import Shard
        target = tmp_path / 'subject.py'
        target.write_text('def value(x):\n    return x + 1\n')
        (tmp_path / 'test_subject.py').write_text('def describe_subject():\n    def it_a(): pass\n    def it_b(): pass\n')
        point = MutationPoint(str(target), 'subject', 2, 4, 'BinOp', 'Add', None)
        mutants = [Mutant(point, 'Sub', 0), Mutant(point, 'Mult', 1)]
        ids = ['test_subject.py::describe_subject::it_a', 'test_subject.py::describe_subject::it_b']
        selectors = [ids[:], ids[:]]
        path = tmp_path / 'plan.json'
        args = ([str(target)], {'subject': str(target)}, mutants, ids, selectors)
        sealed = {ids[0]: 10.0, ids[1]: 20.0}
        live = {ids[0]: 0.1, ids[1]: 0.2}
        Shard(path, tmp_path, count=2, write=True).resolve(*args, sealed)
        assert Shard(path, tmp_path, count=2).resolve(*args, live) == sealed
        serial = Shard(path, tmp_path, count=2, serial=True)
        assert serial.resolve(*args, live) is live
        from pytest_leela.shard import ShardError
        for bad in ([list(reversed(ids)), ids[:]], [ids[:]]):
            with pytest.raises(ShardError):
                serial.resolve(*args[:4], bad, live)


    @pytest.mark.parametrize('extra', [
        {}, {'leela_jsonl': 'events.jsonl', 'leela_shard': '0/2'},
        {'leela_jsonl': 'events.jsonl', 'leela_write_plan': 'other.json'},
        {'leela_jsonl': 'events.jsonl', 'leela_optimize_order': True},
    ])
    def it_verification_only_serial_rejects_ambiguous_modes(tmp_path, extra):
        from unittest.mock import Mock
        from pytest_leela.plugin import _shard_options
        options = {'leela_verify_plan': 'plan.json', **extra}
        config = Mock(rootpath=tmp_path, inipath=None)
        config.getoption.side_effect = lambda name, default=None: options.get(name, default)
        with pytest.raises(pytest.UsageError):
            _shard_options(config)
