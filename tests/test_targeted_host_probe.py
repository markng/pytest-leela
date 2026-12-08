"""Small real-process seam test, not a hosted or mutant-verdict receipt."""
import json
import os
from pathlib import Path
import subprocess

import pytest

from scripts import targeted_host_probe as probe


def test_real_selector_preflight(tmp_path):
    root = tmp_path / 'fixture'
    root.mkdir()
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    (root / 'calc.py').write_text('def value(x):\n    return x + 2 + 0\n')
    (root / 'test_calc.py').write_text(
        'from calc import value\n'
        'def test_one():\n    assert value(1) == 3\n'
        'def test_two():\n    assert value(2) == 4\n')
    (root / 'pytest.ini').write_text('[pytest]\npythonpath=.\n')
    (root / 'conftest.py').write_text(
        'import os\nimport pytest_leela.engine as engine\n'
        'original = engine.Engine._tests_for\n'
        'def selectors(*args):\n'
        '    ids = original(*args)\n'
        '    return list(reversed(ids)) if os.environ.get("PROBE_REVERSE") else ids\n'
        'engine.Engine._tests_for = staticmethod(selectors)\n'
        'def forbidden(*args, **kwargs):\n'
        '    raise AssertionError("mutant dispatch forbidden")\n'
        'engine.run_tests_for_mutant = forbidden\n')
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test',
                    '-c', 'user.email=test@example.com', 'commit', '--allow-empty', '-qm', 'fixture'], check=True)
    output = tmp_path / 'evidence'
    report = probe.run(root, output, targets=['calc.py'], tests=['test_calc.py'])
    assert report['ordered_selectors_equal']
    assert report['occurrences'] > 2
    assert report['executed'] is False
    snapshots = [json.loads((output / f'{lane}.selectors.json').read_text())
                 for lane in ('planner', 'serial', 'planned-0', 'planned-1')]
    assert all(len(s['selectors']) == report['occurrences'] for s in snapshots)
    assert snapshots[1]['effective_times'] == snapshots[1]['live_times']
    assert snapshots[2]['effective_times'] == snapshots[0]['effective_times']
    env = dict(os.environ, PROBE_REVERSE='1')
    env['PYTHONPATH'] = str(Path(probe.__file__).resolve().parents[1])
    rejected = output / 'rejected.json'
    result = subprocess.run([
        __import__('sys').executable, '-m', 'pytest', '-p', 'scripts.targeted_host_probe',
        '--leela', '--target', 'calc.py', 'test_calc.py',
        '--leela-verify-plan', str(output / 'plan.json'),
        '--leela-jsonl', str(output / 'rejected.jsonl'),
        '--host-selector-output', str(rejected),
    ], cwd=root, env=env, capture_output=True, timeout=30)
    assert result.returncode != 0
    assert 'local full mutation plan does not match' in result.stdout.decode()
    assert json.loads(rejected.read_text())['verified'] is False
    assert (output / 'rejected.jsonl').read_bytes() == b''
    assert not (output / 'rejected.jsonl.receipt.json').exists()
    snapshots[1]['selectors'][0].reverse()
    with pytest.raises(ValueError, match='selector/identity mismatch'):
        probe.compare(snapshots)
    with pytest.raises(FileExistsError):
        probe.run(root, output, targets=['calc.py'])
