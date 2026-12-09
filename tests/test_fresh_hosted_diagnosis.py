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
        (tmp_path / 'serial.stacks.log').write_text(
            json.dumps(dict(event='runner-attempt', record=attempt)) + '\n')
        report = fresh.summarize(tmp_path, plan, fresh.NEW_IDS)
        target = report['lanes']['serial']['targets'][0]
        assert target['attempts'] == [attempt, dict(attempt, mutated=False)]
        assert target['observer_attempts'] == [attempt]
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


def describe_fresh_lane_retention():
    def it_attempts_all_lanes_even_if_one_fails_without_forging_completion(tmp_path, monkeypatch):
        root = Path(__file__).resolve().parents[1]
        gate = tmp_path / 'gate'
        gate.mkdir()
        for lane in ('planner', *fresh.LANES):
            (gate / f'{lane}.selectors.json').write_text(json.dumps({'seal': 'fixture'}))
            (gate / f'{lane}.execution.json').write_text(json.dumps({'argv': []}))
        (gate / 'plan.json').write_text('{}')
        plan = SimpleNamespace(seal='fixture', occurrences=[[424, 'a.py', 'a', 1, 0, 'Add', 'Sub']],
                               members=[[424], []])
        monkeypatch.setattr(fresh.replay, '_load_plan', lambda path: plan)
        monkeypatch.setattr(fresh.replay.probe, 'compare', lambda snapshots: None)
        monkeypatch.setattr(fresh.replay, 'lane_args', lambda *args: [])
        calls = []

        def failed(args, root, env, log, timeout):
            calls.append(log.stem)
            log.write_text('failed before dispatch')
            return dict(returncode=2, outer_timed_out=False)

        monkeypatch.setattr(fresh.replay, 'bounded', failed)
        output = tmp_path / 'output'
        with pytest.raises(ValueError, match='serial:.*planned-0:.*planned-1:'):
            fresh.replay.replay(root, gate, output, [plan.occurrences[0][1:]], keep_going=True)
        assert calls == list(fresh.LANES)
        for lane in fresh.LANES:
            receipt = evidence.read(output / f'{lane}.execution.json')
            assert not receipt['selection_verified']
            assert not receipt['completion_receipt_present']


def describe_external_harness_imports():
    def it_wins_over_the_untouched_sources_namespace_directory(tmp_path):
        import os
        import subprocess
        import sys
        root = Path(__file__).resolve().parents[1]
        (tmp_path / 'scripts').mkdir()
        (tmp_path / 'scripts/four_target_replay.py').write_text('raise RuntimeError("wrong harness")\n')
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(root / 'src'), str(tmp_path), str(root))))
        subprocess.run([sys.executable, '-c',
                        'from pathlib import Path; from scripts import four_target_replay as r; '
                        f'assert Path(r.__file__).resolve() == Path({str(root / "scripts/four_target_replay.py")!r})'],
                       cwd=tmp_path, env=env, check=True)
