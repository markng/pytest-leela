import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import four_target_replay as replay
from scripts import targeted_host_probe as probe


def describe_exact_identity_matching():
    def it_requires_unique_nonduplicate_matches():
        row = [9, 'a.py', 'a', 2, 4, 'Add', 'Sub']
        assert replay.match([row], [row[1:]]) == [9]
        for rows in ([], [row, [10, *row[1:]]]):
            with pytest.raises(ValueError, match='uniquely'):
                replay.match(rows, [row[1:]])
        with pytest.raises(ValueError, match='duplicate'):
            replay.match([row], [row[1:], row[1:]])


def describe_bounded_replay():
    def it_terminates_processes_at_the_outer_deadline(tmp_path):
        result = replay.bounded([sys.executable, '-c', 'import time; time.sleep(20)'],
                                tmp_path, dict(os.environ), tmp_path / 'log', 0.1)
        assert result['outer_timed_out']
        assert result['returncode'] < 0


    @pytest.mark.parametrize('timeout_case', [False, True])
    def it_records_bounded_attempts_and_rejects_selector_divergence(tmp_path, timeout_case):
        root = tmp_path / 'fixture'
        root.mkdir()
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test',
                        '-c', 'user.email=test@example.com', 'commit', '--allow-empty', '-qm', 'fixture'], check=True)
        (root / 'calc.py').write_text('def value(x):\n' +
            ('    while x < 0:\n        pass\n' if timeout_case else '') + '    return x + 2\n')
        (root / 'test_calc.py').write_text('from calc import value\ndef describe_value():\n    def it_adds_two():\n        assert value(1) == 3\n')
        (root / 'pytest.ini').write_text('[pytest]\npythonpath=.\n')
        preflight = tmp_path / 'preflight'
        probe.run(root, preflight, targets=['calc.py'], tests=['test_calc.py'])
        plan = json.loads((preflight / 'plan.json').read_text())
        identities = ([row[1:] for row in plan['occurrences'] if row[5:] == ['Lt', 'GtE']]
                      if timeout_case else [row[1:] for row in plan['occurrences'][:2]])
        assert identities
        output = replay.replay(root, preflight, tmp_path / 'replay', identities, timeout=30)
        for lane in ('serial', 'planned-0', 'planned-1'):
            receipt = json.loads((output / f'{lane}.execution.json').read_text())
            assert receipt['returncode'] == 1  # real incomplete-full-shard guard
            assert receipt['bounded_events_complete']
            assert not receipt['completion_receipt_present']
            selection = json.loads((output / f'{lane}.selection.json').read_text())
            assert selection['timing_source'] == ('live' if lane == 'serial' else 'sealed')
            assert selection['effective_times'] == (selection['live_times'] if lane == 'serial' else plan['times'])
            attempts = [json.loads(line) for line in (output / f'{lane}.attempts.jsonl').read_text().splitlines()]
            mutants = [row for row in attempts if row['occurrence'] is not None]
            assert mutants or not receipt['expected_occurrences']
            if timeout_case and receipt['expected_occurrences']:
                assert any(row['timed_out'] and row['deadline_snapshot'] for row in mutants)
            assert all(row['deadline_seconds'] >= 5 for row in mutants if row['mutated'])
            assert all(row['occurrence']['mutant_id'] in receipt['expected_occurrences'] for row in mutants)
        # Selector divergence is rejected by real fingerprint validation before dispatch.
        with (root / 'calc.py').open('a') as stream:
            stream.write('# fingerprint-only change\n')
        with pytest.raises(ValueError, match='incomplete or invalid'):
            replay.replay(root, preflight, tmp_path / 'rejected', identities, timeout=30)
        assert not (tmp_path / 'rejected/serial.jsonl.receipt.json').exists()
        assert (tmp_path / 'rejected/serial.jsonl').read_bytes() == b''
        assert 'local full mutation plan does not match' in (tmp_path / 'rejected/serial.log').read_text()


def describe_replay_eligibility():
    def it_reports_ineligible_candidates_without_executing(tmp_path):
        (tmp_path / 'src/pytest_leela').mkdir(parents=True)
        (tmp_path / 'src/pytest_leela/models.py').write_text('x = 1\n')
        audit = replay.candidate_audit(tmp_path, replay.HISTORICAL)
        assert not audit['eligible']
        assert audit['executed'] is False
        assert all(not row['matches'] for row in audit['identities'])


def describe_original_identity_verification():
    def it_verifies_historical_identities_without_using_the_mapping(monkeypatch):
        from types import SimpleNamespace
        original = replay.HISTORICAL
        rows = [[i, *row] for i, row in enumerate(original)]
        monkeypatch.setattr(replay, '_load_plan', lambda path: SimpleNamespace(occurrences=rows))
        assert replay.verify_original('unused') is original
        rows[1][3] = 1240
        with pytest.raises(ValueError, match='uniquely'):
            replay.verify_original('unused')
        assert replay.HISTORICAL[1][2] == 1133


def describe_current_identity_mapping():
    def it_maps_the_verified_predicate_without_changing_history():
        root = Path(__file__).resolve().parents[1]
        current = replay.current_mapping(root)
        assert current[1] == [*replay.HISTORICAL[1][:2], 1240, 7, 'And', 'Or']
        assert all(tuple(row) == replay.HISTORICAL[i] for i, row in enumerate(current) if i != 1)
        audit = replay.candidate_audit(root, current)
        assert audit['eligible'] and not audit['executed']
        # Eligibility indexes are NOT sealed plan IDs; match the six-field identities.
        occurrences = [[100 + i, *row] for i, row in enumerate(current)]
        assert replay.match(occurrences, current) == [100, 101, 102, 103]
        with pytest.raises(ValueError, match='uniquely'):
            replay.match(occurrences, replay.HISTORICAL)
        current[1][2] = 0
        assert replay.HISTORICAL[1][2] == 1133


    @pytest.mark.parametrize('change', ['move', 'edit', 'duplicate', 'ast-duplicate', 'column'])
    def it_rejects_predicate_drift(tmp_path, change):
        root = Path(__file__).resolve().parents[1]
        checkout = tmp_path / 'checkout'
        subprocess.run(['git', 'clone', '-qs', '--shared', '--no-checkout', str(root), str(checkout)], check=True)
        path = replay.HISTORICAL[1][0]
        subprocess.run(['git', '-C', str(checkout), 'checkout', 'HEAD', '--', path], check=True)
        assert replay.current_mapping(checkout)[1][2] == 1240
        target = checkout / path
        source = target.read_text()
        line = replay.PREDICATE_LINE
        if change == 'move':
            source = '\n' + source
        elif change == 'edit':
            source = source.replace(line, line.replace(' and ', ' or '))
        elif change == 'duplicate':
            source += '\ndef duplicate():\n' + line + '\n        pass\n'
        elif change == 'ast-duplicate':
            source += '\ndef duplicate():\n    if (not confirmation_reason) and confirmation.killing_tests:\n        pass\n'
        else:
            source = source.replace(line, '    if (not confirmation_reason and confirmation.killing_tests):')
        target.write_text(source)
        with pytest.raises(ValueError, match='mapped predicate'):
            replay.current_mapping(checkout)


    def it_rejects_wrong_git_provenance(monkeypatch):
        root = Path(__file__).resolve().parents[1]
        real = subprocess.check_output

        def wrong_origin(args, **kwargs):
            result = real(args, **kwargs)
            if 'blame' in args:
                return result.replace(replay.PREDICATE_ORIGIN[0], '0' * 40, 1)
            return result

        monkeypatch.setattr(subprocess, 'check_output', wrong_origin)
        with pytest.raises(ValueError, match='Git provenance'):
            replay.current_mapping(root)
