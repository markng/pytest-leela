"""Opt-in hosted proof, supplementing Leela's existing completion receipts."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

from pytest_leela.shard import ShardError, _finite_time, _load_plan, _result_evidence, verify_results


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')


def pytest_args(root):
    # Existing self-check's complete target set; no test/target partitioning.
    args = [sys.executable, '-m', 'pytest', '--leela']
    for target in sorted((root / 'src/pytest_leela').glob('*.py')):
        if target.name != '__init__.py':
            args += ['--target', str(target.relative_to(root))]
    return args


def execute(root, plan_path, output, lane):
    plan = _load_plan(plan_path)
    output.mkdir(parents=True, exist_ok=True)
    event_path = output / f'{lane}.jsonl'
    receipt_path = output / f'{lane}.execution.json'
    if event_path.exists() or receipt_path.exists():
        raise ShardError('execution evidence already exists')
    diagnostics = output / f'{lane}.runner.jsonl'
    args = pytest_args(root) + ['--leela-jsonl', str(event_path.resolve()),
                                '--leela-runner-evidence', str(diagnostics.resolve())]
    if lane == 'serial':
        args += ['--leela-verify-plan', str(plan_path.resolve())]
    if lane != 'serial':
        index = int(lane.rsplit('-', 1)[1])
        args += ['--leela-plan', str(plan_path.resolve()), '--leela-shard', f'{index}/{plan.count}']
    started = time.time()
    tick = time.monotonic()
    with (output / f'{lane}.log').open('x') as log:
        result = subprocess.run(args, cwd=root, stdout=log, stderr=subprocess.STDOUT)
    receipt = {
        'schema': 1, 'lane': lane, 'plan': plan.seal,
        'plan_sha256': digest(plan_path), 'argv': args,
        'commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
        'run_id': os.environ.get('GITHUB_RUN_ID', 'local'),
        'run_attempt': os.environ.get('GITHUB_RUN_ATTEMPT', 'local'),
        'job': os.environ.get('GITHUB_JOB', 'local'),
        'runner_name': os.environ.get('RUNNER_NAME', 'local'),
        'runner_environment': os.environ.get('RUNNER_ENVIRONMENT', 'local'),
        'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
        'platform': platform.platform(), 'python': sys.version,
        'cpu_count': os.cpu_count(), 'affinity': sorted(os.sched_getaffinity(0)),
        'resources': {name: Path(name).read_text() if Path(name).is_file() else None
                      for name in ('/proc/meminfo', '/sys/fs/cgroup/cpu.max',
                                   '/sys/fs/cgroup/memory.max')},
        'started': started, 'finished': time.time(),
        'elapsed_seconds': time.monotonic() - tick, 'returncode': result.returncode,
        'jsonl_sha256': digest(event_path) if event_path.exists() else None,
        'runner_sha256': digest(diagnostics) if diagnostics.exists() else None,
        'selection_receipt_sha256': digest(Path(str(event_path) + '.receipt.json'))
            if Path(str(event_path) + '.receipt.json').exists() else None,
    }
    write(receipt_path, receipt)
    if result.returncode not in (0, 1):
        raise ShardError(f'{lane}: pytest exited {result.returncode}')
    if lane == 'serial':
        from pytest_leela.shard import _read_object, receipt_path as completion_path
        expected = _result_evidence(replace(plan, count=1, members=[list(range(len(plan.occurrences)))]), 0, event_path)
        if _read_object(completion_path(event_path)) != expected:
            raise ShardError('invalid serial selection completion receipt')
    else:
        from pytest_leela.shard import _read_object, receipt_path as completion_path
        completion = _read_object(completion_path(event_path))
        if completion != _result_evidence(plan, index, event_path):
            raise ShardError('invalid completion receipt')


def rows(path):
    return {row['mutant_id']: row for row in map(json.loads, path.read_text().splitlines())}


def compare(plan_path, evidence, hosted=False):
    plan = _load_plan(plan_path)
    lanes = ['serial'] + [f'{kind}-{i}' for kind in ('sequential', 'hosted') for i in range(plan.count)]
    receipts = {}
    for lane in lanes:
        path = evidence / f'{lane}.jsonl'
        receipt = json.loads((evidence / f'{lane}.execution.json').read_text())
        if (receipt['schema'] != 1
                or not all(_finite_time(receipt[k]) for k in ('started', 'finished', 'elapsed_seconds'))
                or receipt['lane'] != lane or receipt['plan'] != plan.seal
                or receipt['plan_sha256'] != digest(plan_path)
                or receipt['jsonl_sha256'] != digest(path)
                or receipt['runner_sha256'] != digest(evidence / f'{lane}.runner.jsonl')
                or receipt['selection_receipt_sha256'] != digest(Path(str(path) + '.receipt.json'))
                or receipt['returncode'] not in (0, 1)
                or receipt['finished'] < receipt['started']
                or receipt['elapsed_seconds'] < 0):
            raise ShardError(f'invalid execution receipt: {lane}')
        receipts[lane] = receipt
    for key in ('commit', 'run_id', 'run_attempt', 'python'):
        if len({r[key] for r in receipts.values()}) != 1:
            raise ShardError(f'execution {key} mismatch')
    for kind in ('sequential', 'hosted'):
        verify_results(plan, [evidence / f'{kind}-{i}.jsonl' for i in range(plan.count)])
    from pytest_leela.shard import _read_object, receipt_path as completion_path
    expected_serial = _result_evidence(replace(plan, count=1, members=[list(range(len(plan.occurrences)))]),
                                       0, evidence / 'serial.jsonl')
    if _read_object(completion_path(evidence / 'serial.jsonl')) != expected_serial:
        raise ShardError('invalid serial selection completion receipt')
    workers = [receipts[f'hosted-{i}'] for i in range(plan.count)]
    if hosted:
        if any(r['runner_environment'] != 'github-hosted' or r['run_id'] == 'local' for r in receipts.values()):
            raise ShardError('not GitHub-hosted evidence')
        # Different affinity masks in one boot are NOT independent runners.
        if len({r['boot_id'] for r in workers}) != plan.count:
            raise ShardError('hosted workers share a Linux boot')
        if len({r['runner_name'] for r in workers}) != plan.count:
            raise ShardError('hosted workers share a runner name')
    overlap = max(0, min(r['finished'] for r in workers) - max(r['started'] for r in workers))
    serial = rows(evidence / 'serial.jsonl')
    results = {'serial': serial}
    for kind in ('sequential', 'hosted'):
        results[kind] = {}
        for i in range(plan.count):
            results[kind].update(rows(evidence / f'{kind}-{i}.jsonl'))
    # Absolute paths differ across VMs; relative locations were checked above.
    fields = ('mutant_id', 'module_name', 'lineno', 'col_offset', 'original_op', 'replacement_op', 'verdict')
    disagreements = []
    for i in serial:
        if any(tuple(serial[i][k] for k in fields) != tuple(results[kind][i][k] for k in fields)
               for kind in ('sequential', 'hosted')):
            disagreements.append({'mutant_id': i, **{kind: result[i]['verdict'] for kind, result in results.items()}})
    report = {
        'plan': plan.seal, 'hosted_topology_checked': hosted,
        'occurrences': len(serial), 'agreement': len(serial) - len(disagreements),
        'disagreements': disagreements,
        # Never use score totals for parity: timeout is a DISTINCT verdict.
        'verdicts': {kind: dict(Counter(r['verdict'] for r in result.values())) for kind, result in results.items()},
        'elapsed_seconds': {lane: r['elapsed_seconds'] for lane, r in receipts.items()},
        'worker_overlap_seconds': overlap, 'workers': workers,
    }
    write(evidence / 'comparison.json', report)
    print(json.dumps(report, indent=2))
    return int(bool(disagreements) or (hosted and overlap <= 0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'run', 'compare'])
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--lane', choices=['serial', 'sequential-0', 'sequential-1', 'hosted-0', 'hosted-1'])
    parser.add_argument('--require-hosted', action='store_true')
    args = parser.parse_args()
    root = Path.cwd()
    try:
        if args.action == 'plan':
            args.plan.parent.mkdir(parents=True, exist_ok=True)
            return subprocess.call(pytest_args(root) + ['--leela-write-plan', str(args.plan.resolve()), '--leela-shard-count', '2'])
        if args.action == 'run':
            if args.lane is None:
                parser.error('run requires --lane')
            execute(root, args.plan, args.evidence, args.lane)
            return 0
        return compare(args.plan, args.evidence, args.require_hosted)
    except (ShardError, OSError, ValueError, KeyError) as exc:
        print(f'proof failed: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
