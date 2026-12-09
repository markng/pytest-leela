import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import fresh_hosted_diagnosis as fresh
from scripts import matched_replay_evidence as evidence


def describe_fresh_summary():
    def it_preserves_actual_deadlines_last_phase_and_confirmation_attempts(tmp_path):
        plan = SimpleNamespace(members=[[424, 131], [996, 258]])
        for lane, ids in [('serial', [131, 258, 424, 996]),
                          ('planned-0', [131, 424]), ('planned-1', [258, 996])]:
            selection = dict(matched=ids, selected_test_ids=[['test.py::it_a'] for _ in ids])
            (tmp_path / f'{lane}.selection.json').write_text(json.dumps(selection))
        attempt = dict(occurrence={'mutant_id': 424}, deadline_seconds=5.75,
                       last_nodeid='test.py::it_a', phase='call', timed_out=True)
        (tmp_path / 'serial.attempts.jsonl').write_text(
            json.dumps(attempt) + '\n' + json.dumps(dict(attempt, mutated=False)) + '\n')
        (tmp_path / 'serial.jsonl').write_text(json.dumps(dict(mutant_id=424, verdict='killed')) + '\n')
        report = fresh.summarize(tmp_path, plan, fresh.NEW_IDS)
        target = report['lanes']['serial']['targets'][0]
        assert target['attempts'] == [attempt, dict(attempt, mutated=False)]
        assert target['verdicts'][0]['verdict'] == 'killed'
        assert all(c['ordered_selectors_equal'] for c in report['comparisons'])
        assert not report['historical_predecessor_fidelity']
        assert not report['historical_parity_established']
        assert report['lanes']['planned-1']['targets'][0]['status'] == 'not-assigned'

    def it_does_not_invent_missing_attempts_or_verdicts(tmp_path):
        report = fresh.summarize(tmp_path, SimpleNamespace(members=[[], []]), fresh.NEW_IDS)
        assert report['comparisons'] == []
        assert report['lanes']['serial']['targets'][0]['status'] == 'not-observed'
        assert report['lanes']['serial']['targets'][0]['attempts'] == []


def describe_source_guard():
    def it_rejects_the_instrumented_checkout():
        with pytest.raises(ValueError, match='untouched'):
            fresh.clean_source(Path(__file__).resolve().parents[1])


def describe_immutable_inputs():
    def it_verifies_exact_staged_zips_and_the_mapping_without_dispatch(tmp_path):
        inputs = Path(__file__).resolve().parents[1] / 'diagnostics/cd06f3be'
        old, gate = tmp_path / 'old', tmp_path / 'gate'
        for name, dest in [('original-48125216990.zip', old),
                           ('selectors-48190214004.zip', gate)]:
            assert evidence.digest(inputs / name) == evidence.ARTIFACTS[name]
            evidence.unpack(inputs / name, dest)
        original, _, _ = evidence.verify_original(old)
        plan, _, _ = evidence.verify_gate(gate)
        identities = fresh.replay.current_mapping(inputs.parents[1])
        assert fresh.replay.match(original.occurrences, fresh.replay.HISTORICAL) == fresh.OLD_IDS
        assert fresh.replay.match(plan.occurrences, identities) == fresh.NEW_IDS
