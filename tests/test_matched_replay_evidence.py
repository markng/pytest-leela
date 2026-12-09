import json
from pathlib import Path
import zipfile

import pytest

from scripts import four_target_replay as replay
from scripts import matched_replay_evidence as evidence
from pytest_leela.shard import _digest


def describe_staged_evidence_gate():
    @pytest.fixture
    def gate(tmp_path):
        rows = [[i, 'a.py', 'a', 1, i, 'Add', 'Sub'] for i in range(2)]
        times = {'test_a.py::it_a': 0.1, 'test_a.py::it_b': 0.2}
        plan = dict(schema=2, nonce='fixture', fingerprint='fixture', count=2, runnable=2,
                    occurrences=rows, members=[[0], [1]], times=times, fail_on_error=False)
        plan['seal'] = _digest(plan)
        (tmp_path / 'plan.json').write_text(json.dumps(plan))
        snapshots = []
        for lane in evidence.LANES:
            snapshot = dict(verified=True, executed=False, seal=plan['seal'], fingerprint='fixture',
                            occurrences=rows, test_ids=list(times), selectors=[list(times), list(times)],
                            live_times=times, effective_times=times, planner=lane == 'planner',
                            serial=lane == 'serial', index=int(lane[-1]) if lane.startswith('planned') else 0,
                            count=2)
            snapshots.append(snapshot)
            (tmp_path / f'{lane}.selectors.json').write_text(json.dumps(snapshot))
            (tmp_path / f'{lane}.log').write_text('fixture log')
            (tmp_path / f'{lane}.stacks.log').write_text('')
            if lane != 'planner':
                (tmp_path / f'{lane}.jsonl').write_text('')
            receipt = dict(returncode=0, timeout_seconds=950, elapsed_seconds=1, commit=evidence.PINNED,
                           run_id='48190214004', run_attempt='1', runner_environment='github-hosted',
                           python='3.13.18 fixture', boot_id='fixture', runner='fixture', versions=[], platform='fixture')
            for field, name in [('plan', 'plan.json'), ('snapshot', f'{lane}.selectors.json'),
                                ('log', f'{lane}.log'), ('stack', f'{lane}.stacks.log')]:
                receipt[field + '_sha256'] = evidence.digest(tmp_path / name)
            (tmp_path / f'{lane}.execution.json').write_text(json.dumps(receipt))
        (tmp_path / 'comparison.json').write_text(json.dumps(evidence.probe.compare(snapshots)))
        return tmp_path

    def it_validates_all_lanes_without_dispatch(gate):
        plan, snapshots, receipts = evidence.verify_gate(gate)
        assert len(plan.occurrences) == 2
        assert all(not row['executed'] for row in snapshots)
        assert len(receipts) == 4

    @pytest.mark.parametrize('change', ['log', 'events', 'completion', 'commit', 'versions', 'timeout', 'selectors'])
    def it_rejects_tampering_or_incomplete_context(gate, change):
        if change == 'log':
            (gate / 'serial.log').write_text('tampered')
        elif change == 'events':
            (gate / 'serial.jsonl').write_text('{}\n')
        elif change == 'completion':
            (gate / 'serial.jsonl.receipt.json').write_text('{}')
        else:
            path = gate / 'serial.execution.json'
            receipt = evidence.read(path)
            if change == 'selectors':
                snapshot_path = gate / 'serial.selectors.json'
                snapshot = evidence.read(snapshot_path)
                snapshot['selectors'][0].reverse()
                snapshot_path.write_text(json.dumps(snapshot))
                receipt['snapshot_sha256'] = evidence.digest(snapshot_path)
            else:
                receipt[{'commit': 'commit', 'versions': 'versions', 'timeout': 'timeout_seconds'}[change]] = 'wrong'
            path.write_text(json.dumps(receipt))
        with pytest.raises(ValueError):
            evidence.verify_gate(gate)


def describe_public_archive_handling():
    @pytest.mark.parametrize('name', ['../escape', '/absolute', 'folder/file'])
    def it_refuses_nonflat_archives(tmp_path, name):
        archive = tmp_path / 'fixture.zip'
        with zipfile.ZipFile(archive, 'w') as stream:
            stream.writestr(name, 'not evidence')
        with pytest.raises(ValueError, match='unique flat'):
            evidence.unpack(archive, tmp_path / 'output')
        assert not (tmp_path / 'output').exists()

    def it_refuses_wrong_artifacts_before_bundle_or_replay(tmp_path, monkeypatch):
        monkeypatch.setattr(evidence, 'ARTIFACTS', {'fixture.zip': 'wrong hash'})
        (tmp_path / 'fixture.zip').write_bytes(b'wrong artifact')
        with pytest.raises(ValueError, match='wrong staged artifact'):
            evidence.prepare(tmp_path, tmp_path, tmp_path / 'report.json')
        assert not (tmp_path / 'report.json').exists()


def describe_retained_test_progress():
    def it_records_actual_last_phase_not_a_sampled_stack(tmp_path):
        path = tmp_path / 'progress'
        last = dict(event='node-report', node='test_a.py::it_a', phase='call', outcome='passed', stage='baseline')
        path.write_text('\n'.join(map(json.dumps, [last, {'event': 'main-thread-stack'},
                                                   {'event': 'baseline-end'}, {'event': 'observer-stop'}])))
        progress = evidence.last_progress(path)
        assert progress['last_actual_test_report'] == last
        assert progress['baseline_ended'] and progress['observer_stopped']


def describe_relocated_preserved_wrapper():
    @pytest.mark.parametrize('lane', ['serial', 'planned-0', 'planned-1'])
    def it_relocates_only_output_and_plan_paths_and_outer_observer_budget(lane):
        plan_option = '--leela-verify-plan' if lane == 'serial' else '--leela-plan'
        prior = ['old-python', '-c', 'from scripts.baseline_observer import launch; launch()',
                 '/old/stacks', '45', '950.0', '-p', 'scripts.targeted_host_probe', '--leela',
                 '--target', 'a.py', 'test_a.py', '--host-selector-output', '/old/selectors',
                 plan_option, '/old/plan', '--leela-jsonl', '/old/events']
        saved = prior[:]
        result = replay.lane_args(prior, Path('/new/preflight'), Path('/new/output'), lane,
                                  Path('/new/request'), 950)
        assert prior == saved
        assert result[3:6] == [f'/new/output/{lane}.stacks.log', '45', '950']
        assert result[result.index(plan_option) + 1] == '/new/preflight/plan.json'
        assert result[result.index('--leela-jsonl') + 1] == f'/new/output/{lane}.jsonl'
        assert result[result.index('--target'):result.index('--target') + 3] == ['--target', 'a.py', 'test_a.py']
        assert 'scripts.four_target_replay' in result
        assert not any('/old/' in arg for arg in result)
