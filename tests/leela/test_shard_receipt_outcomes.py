"""Deterministic receipt controls; no clocks or subprocess deadlines required."""

# Import shard inside examples/helpers, not during collection: an import-time
# guard mutant must reach the call-phase contract, not abort the selected suite.

import json
from dataclasses import replace

import pytest

from pytest_leela.models import Mutant, MutantTiming, MutationPoint
from pytest_leela.mutant_events import write_mutant_event


def describe_shard_receipt_outcomes():
    @pytest.mark.parametrize('verdict', ['killed', 'survived', 'timeout', 'error'])
    @pytest.mark.parametrize('receipt_schema', [1, 2])
    def it_keeps_exact_outcomes_and_legacy_policy(tmp_path, monkeypatch, capsys, verdict, receipt_schema):
        from pytest_leela.shard import Plan, Shard, ShardError, main, receipt_path, verify_results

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
    def it_joins_all_four_outcomes_with_mixed_receipts(tmp_path, schemas):
        from pytest_leela.shard import Plan, Shard, ShardError, receipt_path, verify_results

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


def describe_timeout_receipt_integrity():
    @pytest.fixture
    def evidence(tmp_path):
        from pytest_leela.shard import Plan, Shard

        plan = Plan('seal', 1,
                    [[i, 'subject.py', 'subject', i + 2, 4, 'Add', 'Sub'] for i in range(2)],
                    [[0, 1]], {}, 'fingerprint', False)
        path = tmp_path / 'events.jsonl'
        with path.open('w') as stream:
            for i in range(2):
                point = MutationPoint(str(tmp_path / 'subject.py'), 'subject', i + 2,
                                      4, 'BinOp', 'Add', None)
                write_mutant_event(stream, MutantTiming(
                    Mutant(point, 'Sub', i), 'killed', 0.125, timed_out=i == 1,
                ))
        shard = Shard(tmp_path / 'plan.json', tmp_path)
        shard._plan = plan
        return plan, shard, path

    def it_never_folds_a_raw_timeout_into_an_assertion_kill(evidence):
        from pytest_leela.shard import receipt_path, verify_results

        plan, shard, path = evidence
        raw = path.read_bytes()
        assert [json.loads(row)['verdict'] for row in raw.splitlines()] == ['killed', 'timeout']
        shard.complete(path)
        receipt = json.loads(receipt_path(path).read_text())
        assert receipt['outcomes'] == {'killed': 1, 'survived': 0, 'timeout': 1, 'error': 0}
        assert receipt['completed'] == 2
        assert all(type(count) is int for count in receipt['outcomes'].values())
        assert verify_results(plan, [path]) == receipt['outcomes']
        assert path.read_bytes() == raw

    @pytest.mark.parametrize('schema', [1, 2])
    @pytest.mark.parametrize('field', ['schema', 'completed', 'timeout', 'killed'])
    @pytest.mark.parametrize('invalid', [True, 1.0, -1, '1', None])
    def it_rejects_nonexact_receipt_types_and_counts(evidence, schema, field, invalid):
        from pytest_leela.shard import ShardError, receipt_path, verify_results

        plan, shard, path = evidence
        shard.complete(path)
        receipt = json.loads(receipt_path(path).read_text())
        receipt['schema'] = schema
        if schema == 1:
            receipt['outcomes']['killed'] += receipt['outcomes'].pop('timeout')
        if field in ('timeout', 'killed'):
            receipt['outcomes'][field] = invalid
        else:
            receipt[field] = invalid
        receipt_path(path).write_text(json.dumps(receipt))
        with pytest.raises(ShardError, match='does not match'):
            verify_results(plan, [path])

    @pytest.mark.parametrize('schema', [1, 2])
    @pytest.mark.parametrize('change', ['relabel', 'whitespace'])
    def it_binds_both_receipt_versions_to_exact_jsonl_bytes(evidence, schema, change):
        from pytest_leela.shard import ShardError, receipt_path, verify_results

        plan, shard, path = evidence
        shard.complete(path)
        receipt = json.loads(receipt_path(path).read_text())
        receipt['schema'] = schema
        if schema == 1:
            receipt['outcomes']['killed'] += receipt['outcomes'].pop('timeout')
        receipt_path(path).write_text(json.dumps(receipt))
        if change == 'relabel':
            # Legacy aggregate counts are identical after this swap; the byte
            # digest must still reject it, not just compare aggregate outcomes.
            rows = [json.loads(row) for row in path.read_text().splitlines()]
            rows[0]['verdict'], rows[1]['verdict'] = rows[1]['verdict'], rows[0]['verdict']
            path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        else:
            path.write_bytes(path.read_bytes().replace(b'": ', b'":  '))
        with pytest.raises(ShardError, match='does not match'):
            verify_results(plan, [path])

    @pytest.mark.parametrize('change', ['truncated', 'missing', 'duplicate', 'reordered', 'v1-timeout'])
    def it_does_not_complete_invalid_timeout_evidence(evidence, change):
        from pytest_leela.shard import ShardError, receipt_path

        _, shard, path = evidence
        rows = path.read_bytes().splitlines(keepends=True)
        if change == 'truncated':
            path.write_bytes(b''.join(rows)[:-1])
        elif change == 'missing':
            path.write_bytes(rows[0])
        elif change == 'duplicate':
            path.write_bytes(rows[0] * 2)
        elif change == 'reordered':
            path.write_bytes(b''.join(rows[::-1]))
        else:
            row = json.loads(rows[1])
            row['schema_version'] = 1
            path.write_bytes(rows[0] + (json.dumps(row) + '\n').encode())
        with pytest.raises(ShardError):
            shard.complete(path)
        assert not receipt_path(path).exists()

    @pytest.mark.parametrize('schema', [1, 2])
    def it_reads_mixed_jsonl_versions_without_inventing_legacy_timeouts(evidence, schema):
        from pytest_leela.shard import receipt_path, verify_results

        plan, shard, path = evidence
        rows = [json.loads(row) for row in path.read_text().splitlines()]
        # v1 can only say killed, even if historically it was a deadline.
        rows[0]['schema_version'] = 1
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        shard.complete(path)
        receipt = json.loads(receipt_path(path).read_text())
        if schema == 1:
            receipt['schema'] = 1
            receipt['outcomes']['killed'] += receipt['outcomes'].pop('timeout')
            receipt_path(path).write_text(json.dumps(receipt))
        assert verify_results(plan, [path]) == {'killed': 1, 'survived': 0, 'timeout': 1, 'error': 0}
