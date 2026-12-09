"""Offline preparation from staged public evidence; never dispatches mutants."""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import zipfile

from scripts import four_target_replay as replay
from scripts import targeted_host_probe as probe
from pytest_leela.shard import _load_plan, _result_evidence, verify_results

PINNED = 'e98ce4b61bf2754c666c08edcdd29998c0fc3008'
ARTIFACTS = {
    'original-48125216990.zip': '40daa765f9b80cd033a3038d645c06a73f9fd3bec253c8ca77c1679c283d7bf2',
    'selectors-48190214004.zip': 'c28a25df65b9c006a1519b66dc040d9beb58b02d4b168d5563d3c97de9b0a3bb',
    'replay-worker.bundle': '60f1e6db88576fb7b259db08164779e06be100f1954113c01609e5ba518ae303',
}
HEADS = {
    'refs/heads/work/d4561c51-describe-capture': 'e3f229ed746d04578c0a3f1004f407752215ce51',
    'refs/heads/work/d4561c51-describe-convention': '80590d6246b9086601e96498747b3867848bb15e',
    'refs/heads/work/d4561c51-describe-replay': '0b963d4f91348eed949b4190dc08b008b6dec9c1',
}
LANES = ('planner', 'serial', 'planned-0', 'planned-1')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def unpack(path, output):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)) and all(Path(n).name == n for n in names),
                'archive must contain unique flat files')
        require(archive.testzip() is None, 'ZIP CRC mismatch')
        archive.extractall(output)


def verify_gate(path):
    path = Path(path)
    plan = _load_plan(path / 'plan.json')
    snapshots = [read(path / f'{lane}.selectors.json') for lane in LANES]
    comparison = probe.compare(snapshots)
    require(comparison == read(path / 'comparison.json'), 'comparison mismatch')
    require(plan.seal == snapshots[0]['seal'] and plan.fingerprint == snapshots[0]['fingerprint']
            and plan.occurrences == snapshots[0]['occurrences'], 'snapshot does not bind plan')
    receipts = []
    for lane, snapshot in zip(LANES, snapshots):
        receipt = read(path / f'{lane}.execution.json')
        require(receipt['returncode'] == 0 and not receipt.get('timed_out')
                and receipt['timeout_seconds'] == 950 and receipt['elapsed_seconds'] < 950
                and receipt['commit'] == PINNED and receipt['run_id'] == '48190214004'
                and receipt['run_attempt'] == '1' and receipt['runner_environment'] == 'github-hosted'
                and receipt['python'].startswith('3.13.18 '), f'invalid gate receipt: {lane}')
        for field, file in [('plan', 'plan.json'), ('snapshot', f'{lane}.selectors.json'),
                            ('log', f'{lane}.log'), ('stack', f'{lane}.stacks.log')]:
            require(receipt[field + '_sha256'] == digest(path / file), f'{lane}: {field} hash mismatch')
        require(snapshot['effective_times'] == (snapshot['live_times'] if lane == 'serial' else plan.times),
                f'{lane}: timing route mismatch')
        if lane != 'planner':
            require((path / f'{lane}.jsonl').read_bytes() == b''
                    and not (path / f'{lane}.jsonl.receipt.json').exists(), 'unexpected mutation evidence')
        receipts.append(receipt)
    for field in ('boot_id', 'runner', 'versions', 'python', 'platform', 'commit', 'run_id', 'run_attempt'):
        require(all(r[field] == receipts[0][field] for r in receipts), f'gate {field} mismatch')
    require(bool(receipts[0]['boot_id']), 'missing boot identity')
    return plan, snapshots, receipts


def verify_original(path):
    path = Path(path)
    plan = _load_plan(path / 'plan.json')
    replay.verify_original(path / 'plan.json')
    for kind in ('sequential', 'hosted'):
        verify_results(plan, [path / f'{kind}-{i}.jsonl' for i in range(2)])
    serial_plan = replace(plan, count=1, members=[list(range(len(plan.occurrences)))])
    serial = _result_evidence(serial_plan, 0, path / 'serial.jsonl')
    # This historic artifact predates serial completion receipts. Never invent one.
    lanes = {}
    for lane in ('serial', 'sequential-0', 'sequential-1', 'hosted-0', 'hosted-1'):
        receipt = read(path / f'{lane}.execution.json')
        require(receipt['commit'] == replay.HISTORICAL_SOURCE and receipt['run_id'] == '48125216990'
                and receipt['run_attempt'] == '1' and receipt['returncode'] == 0
                and receipt['runner_environment'] == 'github-hosted'
                and receipt['plan'] == plan.seal and receipt['plan_sha256'] == digest(path / 'plan.json')
                and receipt['jsonl_sha256'] == digest(path / f'{lane}.jsonl'), f'invalid original receipt: {lane}')
        rows = [json.loads(line) for line in (path / f'{lane}.jsonl').read_text().splitlines()]
        expected = list(range(len(plan.occurrences))) if lane == 'serial' else plan.members[int(lane[-1])]
        require([r['mutant_id'] for r in rows] == expected, f'{lane}: event order mismatch')
        lanes[lane] = (receipt, rows)
    workers = [lanes[f'hosted-{i}'][0] for i in range(2)]
    require(len({r['boot_id'] for r in workers}) == 2 and len({r['runner_name'] for r in workers}) == 2,
            'original workers not independent')
    require(min(r['finished'] for r in workers) > max(r['started'] for r in workers), 'workers did not overlap')
    comparison = read(path / 'comparison.json')
    require(comparison['plan'] == plan.seal and comparison['occurrences'] == len(plan.occurrences),
            'original comparison plan mismatch')
    disagreements = []
    by_kind = {'serial': {r['mutant_id']: r for r in lanes['serial'][1]}}
    for kind in ('sequential', 'hosted'):
        by_kind[kind] = {r['mutant_id']: r for i in range(2) for r in lanes[f'{kind}-{i}'][1]}
    for i in range(len(plan.occurrences)):
        verdicts = {kind: rows[i]['verdict'] for kind, rows in by_kind.items()}
        if len(set(verdicts.values())) > 1:
            disagreements.append({'mutant_id': i, **verdicts})
    require(disagreements == comparison['disagreements'], 'original disagreements mismatch')
    return plan, lanes, serial


def last_progress(path):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    last = next((r for r in reversed(rows) if r['event'] == 'node-report'), None)
    return {'last_actual_test_report': last,
            'baseline_ended': any(r['event'] == 'baseline-end' for r in rows),
            'observer_stopped': bool(rows) and rows[-1]['event'] == 'observer-stop'}


def verify_bundle(root, evidence):
    bundle = evidence / 'replay-worker.bundle'
    subprocess.run(['git', 'bundle', 'verify', str(bundle)], cwd=root, check=True, capture_output=True)
    heads = subprocess.check_output(['git', 'bundle', 'list-heads', str(bundle)], cwd=root, text=True)
    require({ref: sha for sha, ref in map(str.split, heads.splitlines())} == HEADS, 'bundle refs mismatch')
    # Fetch/import is an explicit handoff step, not an audit side effect.
    subprocess.run(['git', 'merge-base', '--is-ancestor', '18abbff96a9f03193638c197a808c266b86627bf',
                    HEADS['refs/heads/work/d4561c51-describe-replay']], cwd=root, check=True)


def target_record(identity, mapped, old_id, new_id, original, fresh, lanes, snapshots):
    historic = {}
    for lane, (receipt, rows) in lanes.items():
        hits = [(i, row) for i, row in enumerate(rows) if row['mutant_id'] == old_id]
        if not hits:
            continue
        index, row = hits[0]
        historic[lane] = {
            'event': row, 'execution_context': receipt,
            'predecessor_occurrences': [original.occurrences[r['mutant_id']] for r in rows[:index]],
            'last_actual_test': None, 'phase': None, 'ordered_selectors': None,
            'deadline_seconds': None,
            'limitation': 'Verdict event, not an attempt trace; absent fields cannot be recovered from wall time.',
        }
    return {'historical_identity': identity, 'current_identity': mapped,
            'historical_plan_id': old_id, 'fresh_plan_id': new_id, 'original': historic,
            'fresh': {lane: {
                'assigned': lane == 'serial' or new_id in fresh.members[int(lane[-1])],
                'ordered_selectors': snapshot['selectors'][new_id],
                'deadline_seconds': max(2 * sum(snapshot['effective_times'].get(t, 1.0)
                                               for t in snapshot['selectors'][new_id]) + 1, 5),
                'timing_source': 'live-preflight-only' if lane == 'serial' else 'sealed',
                'not_a_replay_attempt': True,
            } for lane, snapshot in zip(LANES[1:], snapshots[1:])}}


def prepare(root, evidence, output):
    root, evidence = Path(root).resolve(), Path(evidence).resolve()
    for name, sha in ARTIFACTS.items():
        require(digest(evidence / name) == sha, f'wrong staged artifact: {name}')
    verify_bundle(root, evidence)
    current = replay.current_mapping(root)
    with tempfile.TemporaryDirectory() as temporary:
        old, new = Path(temporary) / 'original', Path(temporary) / 'selectors'
        unpack(evidence / 'original-48125216990.zip', old)
        unpack(evidence / 'selectors-48190214004.zip', new)
        original, lanes, serial = verify_original(old)
        fresh, snapshots, receipts = verify_gate(new)
        old_ids = replay.match(original.occurrences, replay.HISTORICAL)
        new_ids = replay.match(fresh.occurrences, current)
        targets = [target_record(identity, mapped, old_id, new_id, original, fresh, lanes, snapshots)
                   for identity, mapped, old_id, new_id in zip(replay.HISTORICAL, current, old_ids, new_ids)]
        report = {
            'kind': 'matched-replay-preparation-only', 'executed': False, 'parity_established': False,
            'artifact_sha256': ARTIFACTS, 'bundle_heads': HEADS,
            'wrapper_source': ['18abbff96a9f03193638c197a808c266b86627bf', HEADS['refs/heads/work/d4561c51-describe-replay']],
            'original_plan_seal': original.seal, 'fresh_plan_seal': fresh.seal,
            'original_occurrences': len(original.occurrences), 'original_serial_events_validated': serial['completed'],
            'serial_completion_receipt_present': (old / 'serial.jsonl.receipt.json').exists(),
            'gate': read(new / 'comparison.json'), 'gate_context': receipts[0],
            'last_progress': {lane: last_progress(new / f'{lane}.stacks.log') for lane in LANES},
            'targets': targets,
            'blockers': BLOCKERS,
        }
        probe.write(output, report)
    return report


BLOCKERS = [
    'Original ZIP has no exact per-mutant ordered selectors or collected test order.',
    'Original ZIP has no runner attempts, actual per-attempt deadlines, last test or phase.',
    'Original serial live timing inputs are absent; sealed plan times are not a replacement.',
    'Original-predecessor matched replay is unavailable; event predecessor order alone is insufficient.',
    'Restored harness changes the full-tree fingerprint. Execute only from an untouched pinned worktree with an external harness.',
    'A different hosted boot is new host evidence, not the original host/process state.',
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = prepare(args.root, args.evidence, args.output)
    print(json.dumps({k: report[k] for k in ('kind', 'executed', 'parity_established', 'blockers')}, indent=2))


if __name__ == '__main__':
    main()
