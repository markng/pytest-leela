import json
from pathlib import Path
import subprocess
import zipfile

import pytest

from scripts import four_target_replay as replay
from scripts import matched_replay_evidence as evidence
from scripts import plan_contract as contract
from scripts import targeted_host_probe as probe


def describe_sealed_plan_contract():
    def it_reconstructs_the_exact_staged_fingerprint_without_running_tests(tmp_path):
        root = Path(__file__).resolve().parents[1]
        source = tmp_path / 'source'
        subprocess.run(['git', 'clone', '-qs', '--shared', '--no-checkout', str(root), str(source)], check=True)
        subprocess.run(['git', '-C', str(source), 'checkout', '-q', evidence.PINNED], check=True)
        with zipfile.ZipFile(root / 'diagnostics/cd06f3be/selectors-48190214004.zip') as archive:
            snapshot = json.loads(archive.read('planner.selectors.json'))
            receipt = json.loads(archive.read('planner.execution.json'))
        from pytest_leela.shard import _digest
        shared = contract.reconstruct(source, snapshot, receipt)
        assert _digest(shared) == snapshot['fingerprint']
        assert len(shared[11]) == 1723
        assert len(shared[14]) == 1326
        (source / 'src/pytest_leela/models.py').write_text('# real difference\n')
        with pytest.raises((ValueError, KeyError)):
            contract.reconstruct(source, snapshot, receipt)

    @pytest.mark.parametrize('index', range(len(contract.FIELDS)))
    def it_reports_every_field_without_normalizing_away_differences(index):
        old = [[] for _ in contract.FIELDS]
        new = [[] for _ in contract.FIELDS]
        new[index] = ['difference']
        assert contract.differences(old, new) == {
            contract.FIELDS[index]: {'shared': [], 'local': ['difference']}}


def describe_real_entrypoint_contract_refusal():
    def it_retains_exact_selector_differences_in_every_lane_and_never_dispatches(tmp_path, monkeypatch):
        root = tmp_path / 'fixture'
        root.mkdir()
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test',
                        '-c', 'user.email=test@example.com', 'commit', '--allow-empty', '-qm', 'fixture'], check=True)
        (root / 'calc.py').write_text('def value(x):\n    return x + 2\n')
        (root / 'pytest.ini').write_text('[pytest]\npythonpath=.\n')
        (root / 'test_calc.py').write_text(
            'from calc import value\n'
            'def describe_value():\n'
            '    def it_adds_one():\n        assert value(1) == 3\n'
            '    def it_adds_two():\n        assert value(2) == 4\n')
        (root / 'conftest.py').write_text(
            'import os\nfrom pytest_leela import engine\n'
            'original = engine.Engine._tests_for\n'
            'def selectors(*args):\n'
            '    ids = original(*args)\n'
            '    return list(reversed(ids)) if os.environ.get("CONTRACT_REVERSE") else ids\n'
            'engine.Engine._tests_for = staticmethod(selectors)\n')
        preflight = tmp_path / 'preflight'
        probe.run(root, preflight, targets=['calc.py'], tests=['test_calc.py'], timeout=950)
        snapshot = json.loads((preflight / 'planner.selectors.json').read_text())
        identities = [snapshot['occurrences'][0][1:]]
        good = replay.replay(root, preflight, tmp_path / 'good', identities, timeout=950)
        for lane in ('serial', 'planned-0', 'planned-1'):
            audit = json.loads((good / f'{lane}.selection.json.contract.json').read_text())
            assert audit['differences'] == {}
            assert audit['shared_reconstruction_error'] is None
        monkeypatch.setenv('CONTRACT_REVERSE', '1')
        bad = tmp_path / 'bad'
        with pytest.raises(ValueError, match='serial:.*planned-0:.*planned-1:'):
            replay.replay(root, preflight, bad, identities, timeout=950, keep_going=True)
        from scripts import fresh_hosted_diagnosis as fresh
        from pytest_leela.shard import _load_plan
        report = fresh.summarize(bad, _load_plan(preflight / 'plan.json'), [0])
        for lane in ('serial', 'planned-0', 'planned-1'):
            audit = json.loads((bad / f'{lane}.selection.json.contract.json').read_text())
            assert report['lanes'][lane]['contract_audit'] == audit
            assert set(audit['differences']) == {'selectors'}
            assert audit['differences']['selectors']['shared'] == snapshot['selectors']
            assert audit['differences']['selectors']['local'] == [list(reversed(ids)) for ids in snapshot['selectors']]
            receipt = json.loads((bad / f'{lane}.execution.json').read_text())
            assert receipt['selection.json.contract.json_sha256']
            assert not receipt['outer_timed_out']
            assert not receipt['selection_verified']
            assert (bad / f'{lane}.jsonl').read_bytes() == b''
            assert not (bad / f'{lane}.jsonl.receipt.json').exists()
            assert 'local full mutation plan does not match' in (bad / f'{lane}.log').read_text()


def describe_contract_capture_scope():
    def it_restores_the_real_digest_even_after_refusal():
        from pytest_leela import shard
        original = shard._digest
        value = [[] for _ in contract.FIELDS]
        expected = original(value)
        with pytest.raises(RuntimeError, match='refused'):
            with contract.capture() as records:
                assert shard._digest(value) == expected
                assert records == [value]
                raise RuntimeError('refused')
        assert shard._digest is original
