"""Branch-only bounded replay; never a full-shard completion proof."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import platform
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from scripts import targeted_host_probe as probe
from scripts import plan_contract
from pytest_leela.shard import ShardError, _digest, _load_plan, receipt_path

# Approved exact identity fields only; old numeric IDs are not matching keys.
HISTORICAL = (
    ('src/pytest_leela/models.py', 'pytest_leela.models', 33, 37, 'Add', 'Mult'),
    ('src/pytest_leela/runner.py', 'pytest_leela.runner', 1133, 7, 'And', 'Or'),
    ('src/pytest_leela/engine.py', 'pytest_leela.engine', 208, 8, 'condition', 'negate_condition'),
    ('src/pytest_leela/html_report.py', 'pytest_leela.html_report', 203, 19, 'And', 'Or'),
)


def match(occurrences, identities):
    if len({tuple(row) for row in identities}) != len(identities):
        raise ValueError('duplicate requested identities')
    matched = []
    for identity in identities:
        hits = [row[0] for row in occurrences if tuple(row[1:]) == tuple(identity)]
        if len(hits) != 1:
            raise ValueError(f'identity must match uniquely ({len(hits)} matches): {identity!r}')
        matched.append(hits[0])
    return matched


def verify_original(path):
    plan = _load_plan(Path(path))
    match(plan.occurrences, HISTORICAL)
    return HISTORICAL  # immutable original; never copy raw artifacts or timings


# Pinned provenance, not a location search or a mutation-ID translation.
HISTORICAL_SOURCE = '5fcf022c1b6d6c01bf09ef5a0a4787b7acf67c6e'
PREDICATE_ORIGIN = ('19e690a9b04104a4236b6a5d232d5c2d85ad0fd6', '886')
PREDICATE_LINE = '    if not confirmation_reason and confirmation.killing_tests:'
PREDICATE_AST = ast.dump(ast.parse(PREDICATE_LINE.strip() + '\n    pass').body[0].test)


def current_mapping(root):
    """Prove the explicit 1133:7 -> 1240:7 amendment, or refuse to proceed.

    Original-plan verification must still use HISTORICAL. This function returns
    separate current identities; neither candidate indexes nor plan IDs are keys.
    """
    root = Path(root).resolve()
    path = HISTORICAL[1][0]

    def git(*args):
        return subprocess.check_output(['git', *args], cwd=root, text=True)

    historical_source = git('show', f'{HISTORICAL_SOURCE}:{path}')
    current_source = (root / path).read_text()
    for source, line in ((historical_source, 1133), (current_source, 1240)):
        lines = source.splitlines()
        if (len(lines) < line or lines[line - 1] != PREDICATE_LINE
                or lines.count(PREDICATE_LINE) != 1):
            raise ValueError('mapped predicate moved, edited, or ambiguous')
        hits = [node for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.BoolOp) and ast.dump(node) == PREDICATE_AST]
        if len(hits) != 1 or (hits[0].lineno, hits[0].col_offset) != (line, 7):
            raise ValueError('mapped predicate AST/column is edited or ambiguous')
    for revision, line in ((HISTORICAL_SOURCE, 1133), (None, 1240)):
        # No revision means blame the working tree too, not just committed HEAD.
        args = ['blame', '--porcelain', '-L', f'{line},{line}']
        if revision is not None:
            args.append(revision)
        header = git(*args, '--', path).splitlines()[0].split()
        if tuple(header[:2]) != PREDICATE_ORIGIN or header[2:] != [str(line), '1']:
            raise ValueError('mapped predicate Git provenance mismatch')
    current = [list(row) for row in HISTORICAL]
    current[1][2] = 1240
    return current


def candidate_audit(root, identities):
    """Cheap fail-closed eligibility check, NOT a sealed plan/selector proof."""
    from pytest_leela import engine
    from pytest_leela.config import load_config
    root = Path(root).resolve()
    configured = engine.Engine(enabled_categories=load_config(root).operators)
    rows = []
    for path in sorted((root / 'src/pytest_leela').glob('*.py')):
        if path.name == '__init__.py':
            continue
        source = path.read_text()
        module = 'pytest_leela.' + path.stem
        points = engine.find_mutation_points(source, str(path), module)
        points, _ = engine.enrich_mutation_points(source, points)
        for point in points:
            for replacement in engine.mutations_for(point, configured.use_types,
                                                     allowed_keys=configured._allowed_keys):
                rows.append([len(rows), path.relative_to(root).as_posix(), module,
                             point.lineno, point.col_offset, point.original_op, replacement])
    result = [{'identity': identity, 'matches': [r[0] for r in rows if tuple(r[1:]) == tuple(identity)]}
              for identity in identities]
    return {'kind': 'candidate-eligibility-only', 'executed': False,
            'eligible': all(len(r['matches']) == 1 for r in result), 'identities': result}


class ReplayDispatch:
    """Private dispatch adapter, NOT a verified Shard/completion authority.

    Engine performs its ordinary full baseline before resolve. The real Shard
    validates the FULL fingerprint and returns live/sealed times before narrowing.
    Original lane membership is retained, not repartitioned after narrowing.
    Engine's original runnable count is NOT rewritten: its guard stays real.
    """
    write = False
    serial = True  # skip engine repartition of already membership-filtered lists
    trace_path = None

    def __init__(self, real, request, output):
        self.real, self.request, self.output = real, request, output

    def resolve(self, files, modules, mutants, test_ids, selectors, times):
        # Observe the guarded preimage even on refusal; never substitute it.
        with plan_contract.capture() as contracts:
            try:
                effective = self.real.resolve(files, modules, mutants, test_ids, selectors, times)
            finally:
                if contracts:
                    shared = self.request.get('shared_contract')
                    probe.write(str(self.output) + '.contract.json', {
                        'kind': 'full-plan-contract-audit', 'executed': False,
                        'shared_fingerprint': self.request['reference']['fingerprint'],
                        'local_fingerprint': _digest(contracts[-1]),
                        'shared_reconstruction_error': self.request.get('shared_contract_error'),
                        'local_contract': dict(zip(plan_contract.FIELDS, contracts[-1], strict=True)),
                        'differences': (plan_contract.differences(shared, contracts[-1])
                                        if shared is not None else None),
                    })
        plan = _load_plan(self.real.path)
        matched = match(plan.occurrences, self.request['identities'])
        reference = self.request['reference']
        actual = dict(seal=plan.seal, fingerprint=plan.fingerprint,
                      occurrences=plan.occurrences, test_ids=test_ids, selectors=selectors)
        for field in actual:
            if actual[field] != reference[field]:
                raise ShardError(f'replay selector preflight mismatch: {field}')
        assigned = set(range(len(mutants))) if self.real.serial else set(plan.members[self.real.index])
        chosen = sorted(set(matched) & assigned)
        probe.write(self.output, {
            'kind': 'bounded-replay-selection', 'full_plan_verified': True,
            'full_shard_completion': False, 'serial': self.real.serial,
            'index': self.real.index, 'count': self.real.count, 'matched': chosen,
            'plan_seal': plan.seal, 'timing_source': 'live' if self.real.serial else 'sealed',
            'live_times': times, 'effective_times': effective,
            'selected_test_ids': [selectors[i] for i in chosen],
        })
        mutants[:] = [mutants[i] for i in chosen]
        selectors[:] = [selectors[i] for i in chosen]
        return effective

    def complete(self, path):
        raise ShardError('bounded replay cannot issue a full-shard completion receipt')


def pytest_addoption(parser):
    parser.addoption('--four-replay-request')
    parser.addoption('--four-replay-selection')


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    request = config.getoption('four_replay_request')
    if not request:
        raise ValueError('explicit replay request required')
    plugin = config.pluginmanager.get_plugin('leela-plugin')
    real = getattr(plugin, '_shard', None)
    if real is None or real.write or real.trace_path is not None:
        raise ValueError('replay requires real verification-only serial or planned lane')
    from scripts.baseline_observer import active, install
    if active is not None:
        install(config, active)
    plugin._shard = ReplayDispatch(real, json.loads(Path(request).read_text()),
                                    config.getoption('four_replay_selection'))


def bounded(args, root, env, log, timeout):
    started = time.monotonic()
    timed_out = False
    with log.open('x') as stream:
        child = subprocess.Popen(args, cwd=root, env=env, stdout=stream,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(child.pid, signal.SIGKILL)
            code = child.wait()
    return {'argv': args, 'returncode': code, 'outer_timed_out': timed_out,
            'elapsed_seconds': time.monotonic() - started,
            'log_sha256': hashlib.sha256(log.read_bytes()).hexdigest()}


def lane_args(prior, preflight, output, lane, request, timeout):
    """Relocate artifact paths, never selectors/test argv or mutant deadlines."""
    args = prior[:]
    args[0] = sys.executable
    args[args.index('scripts.targeted_host_probe')] = 'scripts.four_target_replay'
    i = args.index('--host-selector-output')
    args[i:i+2] = ['--four-replay-request', str(request), '--four-replay-selection',
                   str(output / f'{lane}.selection.json')]
    plan_option = '--leela-verify-plan' if lane == 'serial' else '--leela-plan'
    args[args.index(plan_option) + 1] = str(preflight / 'plan.json')
    args[args.index('--leela-jsonl') + 1] = str(output / f'{lane}.jsonl')
    args += ['--leela-runner-evidence', str(output / f'{lane}.attempts.jsonl')]
    if '-c' in args:
        i = args.index('-c')
        if args[i + 1] != 'from scripts.baseline_observer import launch; launch()':
            raise ValueError('unsupported preflight launcher')
        args[i + 2] = str(output / f'{lane}.stacks.log')
        args[i + 4] = str(timeout)  # outer observer budget, not mutant timeout
    return args


def replay(root, preflight, output, identities, timeout=950, keep_going=False):
    timeout = probe.positive_seconds(timeout)
    root, preflight, output = map(lambda p: Path(p).resolve(), (root, preflight, output))
    snapshots = [json.loads((preflight / f'{lane}.selectors.json').read_text())
                 for lane in ('planner', 'serial', 'planned-0', 'planned-1')]
    probe.compare(snapshots)
    plan = _load_plan(preflight / 'plan.json')
    matched = match(plan.occurrences, identities)
    if plan.seal != snapshots[0]['seal']:
        raise ValueError('preflight plan seal mismatch')
    output.mkdir(parents=True, exist_ok=False)
    request = output / 'request.json'
    planner_receipt = json.loads((preflight / 'planner.execution.json').read_text())
    try:
        shared_contract = plan_contract.reconstruct(root, snapshots[0], planner_receipt)
        reconstruction_error = None
    except (ValueError, KeyError, OSError) as exc:
        shared_contract, reconstruction_error = None, str(exc)
    probe.write(request, {'identities': identities, 'reference': snapshots[0],
                          'shared_contract': shared_contract,
                          'shared_contract_error': reconstruction_error})
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join((str(root / 'src'), str(root),
                                         str(Path(__file__).resolve().parents[1]),
                                         env.get('PYTHONPATH', '')))
    failures = []
    for lane in ('serial', 'planned-0', 'planned-1'):
        prior = json.loads((preflight / f'{lane}.execution.json').read_text())
        args = lane_args(prior['argv'], preflight, output, lane, request, timeout)
        events = output / f'{lane}.jsonl'
        receipt = bounded(args, root, env, output / f'{lane}.log', timeout)
        receipt.update(python=sys.version, platform=platform.platform(),
                       commit=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
                       boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                       run_id=env.get('GITHUB_RUN_ID'), run_attempt=env.get('GITHUB_RUN_ATTEMPT'),
                       plan_sha256=hashlib.sha256((preflight / 'plan.json').read_bytes()).hexdigest())
        expected = sorted(matched if lane == 'serial' else
                          set(matched) & set(plan.members[int(lane[-1])]))
        parse_error = None
        try:
            rows = [json.loads(line) for line in events.read_text().splitlines()] if events.exists() else []
            if any(not isinstance(row, dict) or type(row.get('mutant_id')) is not int for row in rows):
                raise ValueError('invalid event identity')
        except (OSError, ValueError) as exc:
            parse_error, rows = str(exc), []
        got = [row['mutant_id'] for row in rows]
        selection_path = output / f'{lane}.selection.json'
        try:
            selection = json.loads(selection_path.read_text()) if selection_path.exists() else {}
            if not isinstance(selection, dict):
                raise ValueError('invalid selection record')
        except (OSError, ValueError) as exc:
            parse_error, selection = str(exc), {}
        selection_valid = (selection.get('full_plan_verified') is True
                           and selection.get('matched') == expected)
        identity_valid = got == expected
        for row in rows:
            if row.get('mutant_id') not in expected:
                identity_valid = False
                continue
            occurrence = plan.occurrences[row['mutant_id']]
            identity_valid &= (Path(str(row.get('file_path', ''))).as_posix().endswith('/' + occurrence[1])
                               and [row.get(k) for k in ('module_name', 'lineno', 'col_offset',
                                                    'original_op', 'replacement_op')] == occurrence[2:])
        log_text = (output / f'{lane}.log').read_text()
        guard_observed = receipt['returncode'] == 1 and any(message in log_text for message in (
            'shard did not complete all assigned occurrences',
            'bounded replay cannot issue a full-shard completion receipt'))
        receipt.update(parse_error=parse_error, completion_guard_observed=guard_observed,
                       selection_verified=selection_valid, identity_valid=identity_valid,
                       expected_occurrences=expected, observed_occurrences=got,
                       bounded_events_complete=got == expected,
                       completion_receipt_present=receipt_path(events).exists(),
                       full_shard_completion=False)
        for suffix in ('jsonl', 'attempts.jsonl', 'selection.json', 'selection.json.contract.json'):
            path = output / f'{lane}.{suffix}'
            receipt[suffix + '_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        probe.write(output / f'{lane}.execution.json', receipt)
        if (parse_error or not guard_observed or not selection_valid or not identity_valid
                or receipt['completion_receipt_present']
                or got != expected or receipt['outer_timed_out']):
            failures.append(f'{lane}: incomplete or invalid bounded replay; inspect retained traces')
            if not keep_going:
                raise ValueError(failures[-1])
    if failures:
        raise ValueError('; '.join(failures))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--original-plan', type=Path)
    source.add_argument('--approved-identities', action='store_true',
                        help='use ONLY the identity fields previously verified locally')
    parser.add_argument('--preflight', type=Path)
    parser.add_argument('--audit-only', action='store_true')
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--timeout', type=probe.positive_seconds, default=950)
    args = parser.parse_args()
    if args.original_plan:
        verify_original(args.original_plan)  # always check unamended historical rows
    identities = current_mapping(Path.cwd())
    audit = candidate_audit(Path.cwd(), identities)
    if args.audit_only or not audit['eligible']:
        probe.write(args.evidence, audit)
        if not audit['eligible']:
            raise SystemExit('Git-proven current identities are not uniquely eligible; no replay dispatched')
        return
    if args.preflight is None:
        parser.error('--preflight is required for execution')
    replay(Path.cwd(), args.preflight, args.evidence, identities, args.timeout)


if __name__ == '__main__':
    main()
