"""Deterministic receipt controls; no clocks or subprocess deadlines required."""

import json
from dataclasses import replace

import pytest

from pytest_leela.models import Mutant, MutantTiming, MutationPoint
from pytest_leela.mutant_events import write_mutant_event
from pytest_leela.shard import Plan, Shard, ShardError, main, receipt_path, verify_results


@pytest.mark.parametrize('verdict', ['killed', 'survived', 'timeout', 'error'])
@pytest.mark.parametrize('receipt_schema', [1, 2])
def test_receipt_control(tmp_path, monkeypatch, capsys, verdict, receipt_schema):
    point = MutationPoint(str(tmp_path / 'subject.py'), 'subject', 2, 4, 'BinOp', 'Add', None)
    plan = Plan('seal', 1, [[0, 'subject.py', 'subject', 2, 4, 'Add', 'Sub']],
                [[0]], {}, 'fingerprint', False)
    path = tmp_path / 'events.jsonl'
    with path.open('w') as stream:
        write_mutant_event(stream, MutantTiming(
            Mutant(point, 'Sub', 0), 'killed' if verdict == 'timeout' else verdict,
            0.125, timed_out=verdict == 'timeout',
        ))
    raw = path.read_bytes()
    shard = Shard(tmp_path / 'plan.json', tmp_path)
    shard._plan = plan
    shard.complete(path)
    receipt = json.loads(receipt_path(path).read_text())
    expected = dict.fromkeys(('killed', 'survived', 'timeout', 'error'), 0)
    expected[verdict] = 1
    assert receipt['schema'] == 2
    assert receipt['outcomes'] == expected
    assert receipt['completed'] == sum(expected.values()) == 1
    if receipt_schema == 1:
        # Reproduce the historical representation, including v2 deadlines.
        receipt['schema'] = 1
        receipt['outcomes']['killed'] += receipt['outcomes'].pop('timeout')
        receipt_path(path).write_text(json.dumps(receipt))
    assert verify_results(plan, [path]) == expected
    assert path.read_bytes() == raw

    monkeypatch.setattr('pytest_leela.shard._load_plan', lambda _: plan)
    monkeypatch.setattr('sys.argv', ['shard', str(shard.path), str(path)])
    assert main() == int(verdict == 'survived')
    assert json.loads(capsys.readouterr().out) == expected
    plan = replace(plan, fail_on_error=True)
    assert main() == int(verdict in ('survived', 'error'))
    assert json.loads(capsys.readouterr().out) == expected

    # Neither version may silently accept a changed outcome count or version.
    receipt['outcomes']['killed'] += 1
    receipt_path(path).write_text(json.dumps(receipt))
    with pytest.raises(ShardError, match='does not match'):
        verify_results(plan, [path])
    receipt['outcomes']['killed'] -= 1
    receipt['schema'] = 3
    receipt_path(path).write_text(json.dumps(receipt))
    with pytest.raises(ShardError, match='does not match'):
        verify_results(plan, [path])


@pytest.mark.parametrize('schemas', [(1, 1), (1, 2), (2, 1), (2, 2)])
def test_join_distinguishes_all_four_outcomes(tmp_path, schemas):
    verdicts = ['killed', 'survived', 'timeout', 'error']
    points = [MutationPoint(str(tmp_path / 'subject.py'), 'subject', i + 2, 4,
                            'BinOp', 'Add', None) for i in range(4)]
    plan = Plan('seal', 2, [[i, 'subject.py', 'subject', p.lineno, 4, 'Add', 'Sub']
                           for i, p in enumerate(points)],
                [[0, 2], [1, 3]], {}, 'fingerprint', True)
    paths = []
    for index, ids in enumerate(plan.members):
        path = tmp_path / f'{index}.jsonl'
        with path.open('w') as stream:
            for i in ids:
                verdict = verdicts[i]
                write_mutant_event(stream, MutantTiming(
                    Mutant(points[i], 'Sub', i),
                    'killed' if verdict == 'timeout' else verdict, 0.125,
                    timed_out=verdict == 'timeout',
                ))
        shard = Shard(tmp_path / 'plan.json', tmp_path, index=index, count=2)
        shard._plan = plan
        shard.complete(path)
        if schemas[index] == 1:
            receipt = json.loads(receipt_path(path).read_text())
            receipt['schema'] = 1
            receipt['outcomes']['killed'] += receipt['outcomes'].pop('timeout')
            receipt_path(path).write_text(json.dumps(receipt))
        paths.append(path)
    expected = dict.fromkeys(verdicts, 1)
    assert verify_results(plan, paths) == expected
    assert verify_results(plan, paths[::-1]) == expected
    for incomplete in ([paths[0]], [paths[0], paths[0]]):
        with pytest.raises(ShardError):
            verify_results(plan, incomplete)
