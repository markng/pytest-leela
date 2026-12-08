"""Opt-in pytest plugin and bounded selector-only orchestrator; never dispatch mutants."""
from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import distributions
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
from types import MethodType

import pytest

from pytest_leela.shard import Shard, SelectionTraceWritten


def write(path, data):
    with Path(path).open('x') as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write('\n')


def pytest_addoption(parser):
    parser.addoption('--host-selector-output')


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    output = config.getoption('host_selector_output')
    if not output:
        raise ValueError('probe plugin requires --host-selector-output')
    plugin = config.pluginmanager.get_plugin('leela-plugin')
    shard = getattr(plugin, '_shard', None)
    if shard is None:
        raise ValueError('probe requires the real serial-verification or shard machinery')
    from scripts.baseline_observer import active, install
    if active is not None:
        install(config, active)
    original = Shard.resolve

    def resolve(self, files, modules, mutants, test_ids, selectors, times):
        # Call the real implementation first: no forged fingerprint, seal,
        # selector ordering, baseline, or planner timing substitution.
        try:
            effective_times = original(self, files, modules, mutants, test_ids, selectors, times)
        except Exception as exc:
            write(output, {'verified': False, 'error': str(exc),
                           'test_ids': test_ids, 'selectors': selectors, 'executed': False})
            raise
        from pytest_leela.shard import _load_plan
        plan = _load_plan(self.path)
        write(output, {
            'schema': 1, 'kind': 'selector-only-preflight', 'verified': True,
            'executed': False, 'serial': self.serial, 'planner': self.write,
            'index': self.index, 'count': self.count, 'seal': plan.seal,
            'fingerprint': plan.fingerprint, 'occurrences': plan.occurrences,
            'test_ids': test_ids, 'selectors': selectors,
            'live_times': times, 'effective_times': effective_times,
        })
        # Existing plugin handles this exception before engine dispatch. Even
        # planning stops here; the real resolver has already written its plan.
        raise SelectionTraceWritten

    # Scope to this configured lane: fixture/unit-test Shards stay untouched.
    shard.resolve = MethodType(resolve, shard)
    config._host_probe_shard = shard


def pytest_unconfigure(config):
    shard = getattr(config, '_host_probe_shard', None)
    if shard is not None:
        del shard.resolve


def compare(snapshots):
    reference = snapshots[0]
    fields = ('seal', 'fingerprint', 'occurrences', 'test_ids', 'selectors')
    if any(not s['verified'] or s['executed'] for s in snapshots):
        raise ValueError('missing verified no-dispatch snapshot')
    if any(s[k] != reference[k] for s in snapshots[1:] for k in fields):
        raise ValueError('ordered selector/identity mismatch')
    if (len(snapshots) != 4 or not reference['planner']
            or not snapshots[1]['serial'] or snapshots[1]['planner']
            or any(s['serial'] or s['planner'] or s['index'] != i
                   for i, s in enumerate(snapshots[2:]))):
        raise ValueError('missing planner/verification-only serial/planned lanes')
    return {'schema': 1, 'kind': 'selector-only-preflight', 'executed': False,
            'ordered_selectors_equal': True, 'occurrences': len(reference['occurrences']),
            'tests': len(reference['test_ids']), 'plan_seal': reference['seal'],
            'limitation': 'No mutant verdicts, historical parity, or causal attribution.'}


def positive_seconds(value):
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError('timeout must be finite and positive')
    return value


def run(root, output, targets=None, tests=None, require_hosted=False, timeout=480, stack_interval=45):
    # This is the outer diagnostic lane budget, never a mutant deadline.
    timeout = positive_seconds(timeout)
    root, output = Path(root).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    if require_hosted and (os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted'
                           or platform.python_version() != '3.13.18'):
        raise ValueError('requires GitHub-hosted Python 3.13.18')
    plan = output / 'plan.json'
    # Dedicated-file sampling is independent of pytest's faulthandler timer.
    pytest_with_stacks = 'from scripts.baseline_observer import launch; launch()'
    base = ['-p', 'scripts.targeted_host_probe', '--leela']
    for target in targets or [str(p.relative_to(root)) for p in
                              sorted((root / 'src/pytest_leela').glob('*.py'))
                              if p.name != '__init__.py']:
        base += ['--target', target]
    base += tests or []
    env = dict(os.environ)
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1]) + os.pathsep + env.get('PYTHONPATH', '')
    snapshots = []
    for lane in ('planner', 'serial', 'planned-0', 'planned-1'):
        snapshot = output / f'{lane}.selectors.json'
        stacks = output / f'{lane}.stacks.log'
        args = [sys.executable, '-c', pytest_with_stacks, str(stacks), str(stack_interval), str(timeout)] + base + [
            '--host-selector-output', str(snapshot)]
        if lane == 'planner':
            args += ['--leela-write-plan', str(plan), '--leela-shard-count', '2']
        elif lane == 'serial':
            args += ['--leela-verify-plan', str(plan), '--leela-jsonl', str(output / 'serial.jsonl')]
        else:
            args += ['--leela-plan', str(plan), '--leela-shard', f'{lane[-1]}/2',
                     '--leela-jsonl', str(output / f'{lane}.jsonl')]
        started = time.monotonic()
        receipt = {'timeout_seconds': timeout, 'argv': args, 'python': sys.version, 'platform': platform.platform(),
                   'commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
                   'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                   'run_id': env.get('GITHUB_RUN_ID'), 'run_attempt': env.get('GITHUB_RUN_ATTEMPT'),
                   'runner': env.get('RUNNER_NAME'), 'runner_environment': env.get('RUNNER_ENVIRONMENT'),
                   'versions': sorted((d.metadata['Name'], d.version) for d in distributions())}
        try:
            with (output / f'{lane}.log').open('x') as log:
                result = subprocess.run(args, cwd=root, env=env, stdout=log,
                                        stderr=subprocess.STDOUT, timeout=timeout)
            receipt['returncode'] = result.returncode
        except subprocess.TimeoutExpired:
            receipt['timed_out'] = True
            raise
        finally:
            receipt['elapsed_seconds'] = time.monotonic() - started
            receipt['stack_file'] = stacks.name
            receipt['stack_sha256'] = hashlib.sha256(stacks.read_bytes()).hexdigest() if stacks.exists() else None
            receipt['log_sha256'] = hashlib.sha256((output / f'{lane}.log').read_bytes()).hexdigest()
            receipt['plan_sha256'] = hashlib.sha256(plan.read_bytes()).hexdigest() if plan.exists() else None
            receipt['snapshot_sha256'] = hashlib.sha256(snapshot.read_bytes()).hexdigest() if snapshot.exists() else None
            write(output / f'{lane}.execution.json', receipt)
        if result.returncode != 0:
            raise ValueError(f'{lane} failed; see retained log')
        snapshots.append(json.loads(snapshot.read_text()))
    for lane in ('serial', 'planned-0', 'planned-1'):
        events = output / f'{lane}.jsonl'
        if events.read_bytes() or Path(str(events) + '.receipt.json').exists():
            raise ValueError('unexpected mutant events/completion receipt')
    report = compare(snapshots)
    write(output / 'comparison.json', report)
    print(json.dumps(report, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--require-hosted', action='store_true')
    parser.add_argument('--timeout', type=positive_seconds, default=480, metavar='SECONDS',
                        help='outer wall budget per selector-only lane (default: 480); '
                             'includes initial tests and clean baseline, not a mutant deadline')
    args = parser.parse_args()
    run(Path.cwd(), args.evidence, require_hosted=args.require_hosted, timeout=args.timeout)


if __name__ == '__main__':
    main()
