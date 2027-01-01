"""Real-process smoke proof of the CI seam, not a hosted performance claim."""
import importlib.util
import json
from pathlib import Path
import subprocess
import shutil

import pytest


SCRIPT = Path(__file__).parents[1] / 'scripts/hosted_shard_proof.py'


@pytest.fixture(scope="module")
def proof():
    spec = importlib.util.spec_from_file_location('hosted_shard_proof', SCRIPT)
    proof = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proof)
    return proof


@pytest.fixture(scope="module")
def completed_run(tmp_path_factory, proof):
    # Run all five lanes once. Each verifier receives its own disposable copy.
    tmp_path = tmp_path_factory.mktemp("proof")
    with pytest.MonkeyPatch.context() as monkeypatch:
        return _run_lanes(tmp_path, monkeypatch, proof)


def _run_lanes(tmp_path, monkeypatch, proof):
    # These subprocesses run sequentially on one host, even when pytest runs in CI.
    for name in ('GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT', 'GITHUB_JOB',
                 'RUNNER_NAME', 'RUNNER_ENVIRONMENT'):
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / 'checkout'
    root.mkdir()
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test', '-c', 'user.email=test@example.com',
                    'commit', '--allow-empty', '-qm', 'fixture'], check=True)
    target = root / 'src/pytest_leela'
    target.mkdir(parents=True)
    (target / 'calc.py').write_text('def value(x):\n    return x + 2 + 0\n\ndef other(x):\n    return x * 2\n')
    (root / 'test_calc.py').write_text(
        'from calc import value, other\n\ndef describe_calc():\n    def it_value():\n        assert value(2) == 4\n'
        '\n    def it_value_again():\n        assert value(1) == 3\n'
        '\n    def it_other():\n        assert other(0) == 0\n')
    (root / 'conftest.py').write_text(
        'import os\nfrom pytest_leela.engine import Engine\n'
        'original = Engine._tests_for\n'
        'def selectors(*args):\n'
        '    ids = original(*args)\n'
        '    return list(reversed(ids)) if os.environ.get("PROOF_REVERSE") else ids\n'
        'Engine._tests_for = staticmethod(selectors)\n')
    (root / 'pytest.ini').write_text('[pytest]\npythonpath=src/pytest_leela\n')
    output = tmp_path / 'evidence'
    output.mkdir()
    plan = output / 'plan.json'
    result = subprocess.run(proof.pytest_args(root) + [
        '--leela-write-plan', str(plan), '--leela-shard-count', '2'], cwd=root, capture_output=True)
    assert result.returncode == 0, result.stdout.decode() + result.stderr.decode()
    for lane in ('serial', 'sequential-0', 'sequential-1', 'hosted-0', 'hosted-1'):
        worktree = root
        if lane.startswith('hosted-'):
            worktree = tmp_path / lane
            shutil.copytree(root, worktree)
        proof.execute(worktree, plan, output, lane)
    return tmp_path


@pytest.fixture
def evidence(tmp_path, completed_run):
    output = tmp_path / 'evidence'
    shutil.copytree(completed_run / 'evidence', output)
    shutil.copytree(completed_run / 'checkout', tmp_path / 'checkout')
    return output / 'plan.json', output


def describe_hosted_shard_proof():
    def it_checks_real_serial_and_planned_execution_receipts(evidence, proof):
        plan, output = evidence
        assert proof.compare(plan, output) == 0
        report = json.loads((output / 'comparison.json').read_text())
        assert report['agreement'] == report['occurrences'] > 2
        assert report['verdicts']['serial'].keys() == {'killed', 'survived'}
        assert report['verdicts']['serial'] == report['verdicts']['hosted']
        assert report['hosted_topology_checked'] is False
        argv = json.loads((output / 'serial.execution.json').read_text())['argv']
        assert '--leela-verify-plan' in argv and '--leela-shard' not in argv
        serial = proof.rows(output / 'serial.jsonl')
        worker = proof.rows(output / 'hosted-0.jsonl')
        first = next(iter(worker))
        assert serial[first]['file_path'] != worker[first]['file_path']
        assert all(t > 0 for t in report['elapsed_seconds'].values())
        with pytest.raises(proof.ShardError, match='not GitHub-hosted'):
            proof.compare(plan, output, hosted=True)
        path = output / 'hosted-0.jsonl'
        path.write_bytes(path.read_bytes()[:-1])
        with pytest.raises(proof.ShardError, match='invalid execution receipt'):
            proof.compare(plan, output)


    def it_fails_closed_and_keeps_timeout_distinct(evidence, proof):
        from pytest_leela.shard import _load_plan, _result_evidence, receipt_path

        plan_path, output = evidence
        plan = _load_plan(plan_path)
        # Synthetic verdict change with refreshed checksums tests parity, not just
        # corruption. It is not evidence that a real mutant hit a deadline.
        event = output / 'hosted-0.jsonl'
        data = [json.loads(line) for line in event.read_text().splitlines()]
        changed_id = data[0]['mutant_id']
        assert data[0]['verdict'] != 'timeout'
        data[0]['verdict'] = 'timeout'
        data[0].pop('assertion_backed', None)  # A timeout has no assertion evidence.
        event.write_text(''.join(json.dumps(row) + '\n' for row in data))
        receipt_path(event).write_text(json.dumps(_result_evidence(plan, 0, event)))
        execution = output / 'hosted-0.execution.json'
        run = json.loads(execution.read_text())
        run['jsonl_sha256'] = proof.digest(event)
        run['selection_receipt_sha256'] = proof.digest(receipt_path(event))
        execution.write_text(json.dumps(run))
        assert proof.compare(plan_path, output) == 1
        report = json.loads((output / 'comparison.json').read_text())
        assert report['verdicts']['hosted']['timeout'] == 1
        assert report['disagreements'][0]['mutant_id'] == changed_id
        assert report['disagreements'][0]['hosted'] == 'timeout'
        assert report['agreement'] == report['occurrences'] - 1
        receipt_path(event).unlink()
        with pytest.raises((proof.ShardError, OSError)):
            proof.compare(plan_path, output)


    def it_rejects_same_guest_workers(evidence, proof):
        plan, output = evidence
        for path in output.glob('*.execution.json'):
            data = json.loads(path.read_text())
            data.update(runner_environment='github-hosted', run_id='12345')
            path.write_text(json.dumps(data))
        with pytest.raises(proof.ShardError, match='share a Linux boot'):
            proof.compare(plan, output, hosted=True)
        path = output / 'hosted-0.execution.json'
        data = json.loads(path.read_text())
        data['boot_id'] = 'other-boot'
        path.write_text(json.dumps(data))
        with pytest.raises(proof.ShardError, match='share a runner name'):
            proof.compare(plan, output, hosted=True)


    def it_requires_observed_overlap(evidence, proof):
        plan, output = evidence
        # Synthetic hosted metadata exercises acceptance predicates only.
        for i, path in enumerate(sorted(output.glob('*.execution.json'))):
            data = json.loads(path.read_text())
            data.update(runner_environment='github-hosted', run_id='12345',
                        runner_name=f'runner-{i}', boot_id=f'boot-{i}',
                        started=100, finished=110, elapsed_seconds=10)
            path.write_text(json.dumps(data))
        assert proof.compare(plan, output, hosted=True) == 0
        report = output / 'comparison.json'
        assert json.loads(report.read_text())['worker_overlap_seconds'] == 10
        report.unlink()
        path = output / 'hosted-1.execution.json'
        data = json.loads(path.read_text())
        data.update(started=120, finished=130)
        path.write_text(json.dumps(data))
        assert proof.compare(plan, output, hosted=True) == 1
        assert json.loads(report.read_text())['worker_overlap_seconds'] == 0


    def it_rejects_ordered_selector_mismatch(evidence, monkeypatch, proof):
        plan, output = evidence
        root = output.parent / 'checkout'
        monkeypatch.setenv('PROOF_REVERSE', '1')
        rejected = output.parent / 'rejected'
        with pytest.raises(proof.ShardError):
            proof.execute(root, plan, rejected, 'serial')
        assert 'local full mutation plan does not match' in (rejected / 'serial.log').read_text()
        assert (rejected / 'serial.jsonl').read_bytes() == b''
        assert not (rejected / 'serial.jsonl.receipt.json').exists()


    def it_binds_scoped_evidence_to_exact_occurrences(evidence, proof):
        from pytest_leela.shard import _load_plan
        path, output = evidence
        plan = _load_plan(path)
        for lane in ('serial', 'sequential-0', 'sequential-1', 'hosted-0', 'hosted-1'):
            data = [json.loads(line) for line in (output / f'{lane}.runner.jsonl').read_text().splitlines()]
            attempts = [row for row in data if row['occurrence'] is not None]
            expected = list(range(len(plan.occurrences))) if lane == 'serial' else plan.members[int(lane[-1])]
            assert [row['occurrence']['mutant_id'] for row in attempts] == expected
            for row in attempts:
                identity = row['occurrence']
                occurrence = plan.occurrences[identity['mutant_id']]
                point = identity['point']
                assert [point['module_name'], point['lineno'], point['col_offset'], point['original_op'], identity['replacement_op']] == occurrence[2:]
                assert row['selected_test_ids'] == row['collected_test_ids']
                assert row['attempt'] == 1
                assert row['deadline_seconds'] >= 5
                assert row['watchdog']['timer-armed']
                assert row['watchdog']['timer-cancelled']
