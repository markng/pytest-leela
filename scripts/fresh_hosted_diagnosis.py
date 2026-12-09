"""Fresh bounded diagnosis from verified evidence, with an external harness."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

from scripts import four_target_replay as replay
from scripts import matched_replay_evidence as evidence
from scripts import targeted_host_probe as probe

LANES = ('serial', 'planned-0', 'planned-1')
OLD_IDS = [423, 980, 131, 257]
NEW_IDS = [424, 996, 131, 258]


def clean_source(root):
    root = Path(root).resolve()
    sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    status = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=all'],
                                     cwd=root, text=True)
    if sha != evidence.PINNED or status:
        raise ValueError('requires untouched e98ce4b source, with external harness and output')
    return sha


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def summarize(output, plan, matched):
    """Retain actual attempts, including confirmations, not inferred test order."""
    lanes = {}
    for lane in LANES:
        path = output / f'{lane}.selection.json'
        selection = evidence.read(path) if path.exists() else None
        attempts = rows(output / f'{lane}.attempts.jsonl')
        observed_attempts = [row['record'] for row in rows(output / f'{lane}.stacks.log')
                             if row.get('event') == 'runner-attempt']
        events = rows(output / f'{lane}.jsonl')
        targets = []
        for old, new in zip(OLD_IDS, matched):
            assigned = lane == 'serial' or new in plan.members[int(lane[-1])]
            actual = [a for a in attempts if (a.get('occurrence') or {}).get('mutant_id') == new]
            verdicts = [e for e in events if e['mutant_id'] == new]
            targets.append(dict(original_id=old, fresh_id=new, assigned=assigned,
                                attempts=actual,
                                observer_attempts=[a for a in observed_attempts
                                    if (a.get('occurrence') or {}).get('mutant_id') == new],
                                verdicts=verdicts,
                                status='observed' if verdicts else ('not-observed' if assigned else 'not-assigned')))
        receipt = output / f'{lane}.execution.json'
        audit = output / f'{lane}.selection.json.contract.json'
        lanes[lane] = dict(selection=selection, targets=targets,
                           contract_audit=evidence.read(audit) if audit.exists() else None,
                           execution=evidence.read(receipt) if receipt.exists() else None)
    serial = lanes['serial']['selection']
    comparisons = []
    for lane in LANES[1:]:
        planned = lanes[lane]['selection']
        if serial is not None and planned is not None:
            serial_selectors = dict(zip(serial['matched'], serial['selected_test_ids']))
            comparisons.append(dict(lane=lane, ordered_selectors_equal=all(
                serial_selectors[i] == ids for i, ids in
                zip(planned['matched'], planned['selected_test_ids']))))
    verdict_comparison = []
    for index, (old, new) in enumerate(zip(OLD_IDS, matched)):
        actual = {lane: data['targets'][index]['verdicts'] for lane, data in lanes.items()
                  if data['targets'][index]['assigned']}
        verdict_comparison.append(dict(original_id=old, fresh_id=new, fresh_verdict_events=actual,
                                       complete=all(len(events) == 1 for events in actual.values()),
                                       verdicts_equal=(all(len(events) == 1 for events in actual.values())
                                           and len({events[0]['verdict'] for events in actual.values()}) == 1)))
    return dict(verdict_comparison=verdict_comparison, kind='fresh-four-mutant-diagnosis', historical_predecessor_fidelity=False,
                historical_parity_established=False, lanes=lanes, comparisons=comparisons,
                limitation='Fresh bounded attempts, not original predecessor replay or full shard completion.')


def run(root, inputs, output, timeout=950, require_hosted=True):
    root, inputs, output = (Path(p).resolve() for p in (root, inputs, output))
    clean_source(root)
    if output.is_relative_to(root) or Path(__file__).resolve().is_relative_to(root):
        raise ValueError('harness and evidence must be external to source')
    if require_hosted and (os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted'
                           or platform.python_version() != '3.13.18'):
        raise ValueError('requires native GitHub-hosted Python 3.13.18')
    names = ('original-48125216990.zip', 'selectors-48190214004.zip')
    for name in names:
        evidence.require(evidence.digest(inputs / name) == evidence.ARTIFACTS[name], 'input hash mismatch')
    with tempfile.TemporaryDirectory() as temporary:
        old, gate = Path(temporary) / 'original', Path(temporary) / 'gate'
        evidence.unpack(inputs / names[0], old)
        evidence.unpack(inputs / names[1], gate)
        original, _, _ = evidence.verify_original(old)
        plan, _, _ = evidence.verify_gate(gate)
        identities = replay.current_mapping(root)
        evidence.require(replay.match(original.occurrences, replay.HISTORICAL) == OLD_IDS,
                         'historical identity mismatch')
        matched = replay.match(plan.occurrences, identities)
        evidence.require(matched == NEW_IDS, 'fresh identity mismatch')
        try:
            replay.replay(root, gate, output, identities, timeout, keep_going=True)
        finally:
            if output.exists():
                report = summarize(output, plan, matched)
                report.update(source=evidence.PINNED,
                              boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                              run_id=os.environ.get('GITHUB_RUN_ID'),
                              runner_environment=os.environ.get('RUNNER_ENVIRONMENT'),
                              plan_seal=plan.seal,
                              input_sha256={n: evidence.ARTIFACTS[n] for n in names})
                probe.write(output / 'diagnosis.json', report)
            clean_source(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--inputs', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=probe.positive_seconds, default=950)
    args = parser.parse_args()
    run(args.root, args.inputs, args.output, args.timeout)


if __name__ == '__main__':
    main()
