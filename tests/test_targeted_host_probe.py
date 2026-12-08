"""Small real-process seam test, not a hosted or mutant-verdict receipt."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

from scripts import targeted_host_probe as probe


def describe_targeted_host_probe():
    def it_verifies_real_selectors_without_dispatching_mutants(tmp_path):
        root = tmp_path / 'fixture'
        root.mkdir()
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        (root / 'calc.py').write_text('def value(x):\n    return x + 2 + 0\n')
        (root / 'test_calc.py').write_text(
            'from calc import value\n'
            'def describe_value():\n'
            '    def it_adds_two_to_one():\n        assert value(1) == 3\n'
            '    def it_adds_two_to_two():\n        assert value(2) == 4\n')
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
        for lane in ('planner', 'serial', 'planned-0', 'planned-1'):
            stacks = output / f'{lane}.stacks.log'
            receipt = json.loads((output / f'{lane}.execution.json').read_text())
            assert receipt['stack_file'] == stacks.name
            assert receipt['stack_sha256'] == hashlib.sha256(stacks.read_bytes()).hexdigest()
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

    def it_retains_watchdog_stacks_outside_capture_after_a_subprocess_timeout(tmp_path):
        root = tmp_path / 'fixture'
        root.mkdir()
        subprocess.run(['git', 'init', '-q', str(root)], check=True)
        subprocess.run(['git', '-C', str(root), '-c', 'user.name=Test',
                        '-c', 'user.email=test@example.com', 'commit', '--allow-empty',
                        '-qm', 'fixture'], check=True)
        (root / 'calc.py').write_text('def value(x):\n    return x + 2\n')
        (root / 'pytest.ini').write_text('[pytest]\npythonpath=.\n')
        (root / 'test_wait.py').write_text(
            'import os, time\n'
            'from pathlib import Path\n'
            'def describe_captured_wait():\n'
            '    def it_waits_under_capture(request):\n'
            '        assert request.config.getoption("capture") == "fd"\n'
            '        assert not os.isatty(2)\n'
            '        os.write(2, b"CAPTURE_ONLY_MARKER")\n'
            '        Path("entered").touch()\n'
            '        time.sleep(60)\n')
        output = tmp_path / 'evidence'
        with pytest.raises(subprocess.TimeoutExpired):
            probe.run(root, output, targets=['calc.py'], tests=['test_wait.py'],
                      timeout=5, stack_interval=0.1)
        assert (root / 'entered').exists()
        stacks = output / 'planner.stacks.log'
        stack_bytes = stacks.read_bytes()
        assert b'Timeout (' in stack_bytes
        assert b'it_waits_under_capture' in stack_bytes
        assert b'CAPTURE_ONLY_MARKER' not in stack_bytes
        log = (output / 'planner.log').read_bytes()
        assert b'CAPTURE_ONLY_MARKER' not in log
        assert b'it_waits_under_capture' not in log
        receipt = json.loads((output / 'planner.execution.json').read_text())
        assert receipt['timed_out'] is True
        assert 'returncode' not in receipt
        assert receipt['stack_file'] == stacks.name
        assert receipt['stack_sha256'] == hashlib.sha256(stack_bytes).hexdigest()
        assert receipt['log_sha256'] == hashlib.sha256(log).hexdigest()
        assert receipt['plan_sha256'] is None
        assert receipt['snapshot_sha256'] is None
        assert not (output / 'serial.execution.json').exists()
