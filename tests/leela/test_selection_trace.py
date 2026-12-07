"""Bounded evidence: a verified selector, never a mutation result."""
import json
import sys


def test_verified_selection_trace_cross_run(pytester):
    pytester.makepyfile(
        calc='def double(x):\n    return x * 2\n',
        test_calc='from calc import double\n\ndef test_double():\n    assert double(3) == 6\n',
        test_unrelated='def test_unrelated():\n    assert True\n',
    )
    pytester.makeini('[pytest]')
    args = ('--target=calc.py', '-q', '--basetemp', str(pytester.path.with_name(pytester.path.name + '-runtime')))

    def run(*flags):
        return pytester.run(sys.executable, '-m', 'pytest', *args, *flags, timeout=15)

    assert run('--leela-write-plan=plan.json', '--leela-shard-count=2').ret == 0
    plan_bytes = (pytester.path / 'plan.json').read_bytes()
    plan = json.loads(plan_bytes)

    def trace(name, mutant=0, shard='0/2'):
        return run('--leela-plan=plan.json', f'--leela-shard={shard}',
                   f'--leela-selection-trace={name}', f'--leela-selection-mutant={mutant}')

    for name in ('first.json', 'second.json'):
        result = trace(name)
        assert result.ret == 0
        result.stdout.fnmatch_lines(['*verified selection trace written; no mutants executed*'])
    first = (pytester.path / 'first.json').read_bytes()
    assert first == (pytester.path / 'second.json').read_bytes()
    evidence = json.loads(first)
    assert evidence == {
        'schema': 1, 'kind': 'leela-selection-trace',
        'plan_seal': plan['seal'], 'fingerprint': plan['fingerprint'],
        'index': 0, 'count': 2, 'occurrence': plan['occurrences'][0],
        'selected_test_ids': ['test_calc.py::test_double'], 'executed': False,
    }
    assert trace('first.json').ret == 1
    assert (pytester.path / 'first.json').read_bytes() == first
    assert trace('wrong-shard.json', mutant=1).ret == 1
    assert trace('missing.json', mutant=712).ret == 1
    assert not (pytester.path / 'wrong-shard.json').exists()
    assert not (pytester.path / 'missing.json').exists()
    target = pytester.path / 'calc.py'
    target.write_text(target.read_text() + '# drift\n')
    drift = trace('drift.json')
    assert drift.ret == 1
    drift.stdout.fnmatch_lines(['*local full mutation plan does not match*'])
    assert not (pytester.path / 'drift.json').exists()
    assert (pytester.path / 'plan.json').read_bytes() == plan_bytes
    assert not list(pytester.path.glob('*.jsonl'))
    assert not list(pytester.path.glob('*.receipt.json'))


def test_trace_stops_engine_before_mutant_dispatch(tmp_path, monkeypatch):
    import importlib
    from unittest.mock import Mock
    import pytest
    from pytest_leela.shard import Shard, SelectionTraceWritten

    engine = importlib.import_module('pytest_leela.engine')
    target = tmp_path / 'calc.py'
    target.write_text('def double(x):\n    return x * 2\n')
    monkeypatch.setattr(engine, '_clean_process_state', lambda: None)
    monkeypatch.setattr(engine, '_prepare_source_bytecode', lambda *_: None)
    monkeypatch.setattr(engine.Engine, '_check_baseline', lambda *_: None)
    monkeypatch.setattr(Shard, 'resolve', Mock(side_effect=SelectionTraceWritten))
    dispatch = Mock(side_effect=AssertionError('must not dispatch'))
    monkeypatch.setattr(engine, 'run_tests_for_mutant', dispatch)
    shard = Shard(tmp_path / 'plan.json', tmp_path, trace_path=tmp_path / 'trace.json', trace_mutant=0)
    with pytest.raises(SelectionTraceWritten):
        engine.Engine(use_coverage=False).run([str(target)], test_node_ids=['test'], shard=shard)
    dispatch.assert_not_called()
