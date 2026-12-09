"""Branch-only two-cell timing probe for mutant 131; not a shard receipt."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import os
from pathlib import Path
import platform
import sys
import tempfile
from types import SimpleNamespace

from scripts import fresh_hosted_diagnosis as fresh
from scripts import matched_replay_evidence as evidence
from scripts import four_target_replay as replay
from scripts import targeted_host_probe as probe


def cell(root, gate, output, route):
    import pytest
    from pytest_leela import engine, runner
    from pytest_leela.coverage_tracker import CoveragePlugin
    from pytest_leela.models import Mutant
    from scripts.baseline_observer import Observer, install

    fresh.clean_source(root)
    plan, snapshots, _ = evidence.verify_gate(gate)
    identity = replay.current_mapping(root)[2]
    evidence.require(replay.match(plan.occurrences, [identity]) == [131], 'identity mismatch')
    ids = snapshots[0]['selectors'][131]
    files = sorted({str(root / row[1]) for row in plan.occurrences})
    modules = {row[2]: str(root / row[1]) for row in plan.occurrences}
    sources = {module: Path(path).read_text() for module, path in modules.items()}
    points = engine.find_mutation_points(sources[identity[1]], str(root / identity[0]), identity[1])
    points, _ = engine.enrich_mutation_points(sources[identity[1]], points)
    hits = [point for point in points if (point.lineno, point.col_offset, point.original_op)
            == tuple(identity[2:5])]
    evidence.require(len(hits) == 1, 'ambiguous mutation point')
    mutant = Mutant(hits[0], identity[5], 131)
    observer = Observer(output / f'{route}.stacks.log', 45, 950)
    cleanups = []
    config = SimpleNamespace(pluginmanager=pytest.PytestPluginManager(), add_cleanup=cleanups.append)
    class TimedControl(CoveragePlugin):
        collected_ids = None

        def pytest_collection_finish(self, session):
            self.collected_ids = [item.nodeid for item in session.items]

    coverage = TimedControl(set(files))
    scope = runner.ProjectModuleScope()
    observer.start()
    install(config, observer)
    main = pytest.main

    def baseline_main(*args, **kwargs):
        # One actual control only. Nested tests retain their ordinary pytest.main.
        pytest.main = main
        kwargs['plugins'] = [*(kwargs.get('plugins') or []), coverage]
        return main(*args, **kwargs)

    try:
        pytest.main = baseline_main
        baseline = engine.run_baseline(ids, None, None, scope)
        pytest.main = main
        evidence.require(baseline.exit_code == 0 and not baseline.failures(), 'selected control failed')
        evidence.require(coverage.collected_ids == ids, 'control selector drift')
        live = dict(coverage.test_times)
        evidence.require(set(ids) <= set(live), 'missing live timings')
        effective = plan.times if route == 'sealed' else live
        result = engine.run_tests_for_mutant(mutant, sources, modules, test_ids=ids,
            test_times=effective, scope=scope, known_user_modules=runner.precompute_user_modules(scope))
        probe.write(output / f'{route}.result.json', dict(
            kind='focused-same-selector-timing', source=evidence.PINNED,
            historical_parity_established=False, full_shard_completion=False,
            route=route, identity=identity, selected_test_ids=ids,
            baseline_collected_test_ids=coverage.collected_ids,
            live_times=live, sealed_times=plan.times,
            effective_sum_seconds=sum(effective.get(node, 1.0) for node in ids),
            live_sum_seconds=sum(live[node] for node in ids), result=asdict(result)))
    finally:
        pytest.main = main
        for cleanup in reversed(cleanups):
            cleanup()
        observer.close()
        fresh.clean_source(root)


def run(root, inputs, output, require_hosted=True):
    root, inputs, output = (Path(path).resolve() for path in (root, inputs, output))
    fresh.clean_source(root)
    evidence.require(not output.is_relative_to(root)
                     and not Path(__file__).resolve().is_relative_to(root), 'external harness/output required')
    if require_hosted:
        evidence.require(os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted'
                         and platform.python_version() == '3.13.18', 'native hosted Python 3.13.18 required')
    name = 'selectors-48190214004.zip'
    evidence.require(evidence.digest(inputs / name) == evidence.ARTIFACTS[name], 'input hash mismatch')
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as temporary:
        gate = Path(temporary)
        evidence.unpack(inputs / name, gate)
        evidence.verify_gate(gate)
        env = dict(os.environ)
        env['PYTHONPATH'] = os.pathsep.join((str(root / 'src'), str(Path(__file__).resolve().parents[1])))
        receipts = {}
        for route in ('sealed', 'live'):
            args = [sys.executable, '-m', 'scripts.same_selector_timing', '--root', str(root),
                    '--inputs', str(gate), '--output', str(output), '--cell', route]
            receipts[route] = replay.bounded(args, root, env, output / f'{route}.log', 950)
            probe.write(output / f'{route}.execution.json', receipts[route])
        results = {route: evidence.read(output / f'{route}.result.json')
                   for route in receipts if (output / f'{route}.result.json').exists()}
        attempts = {route: [row['record'] for row in fresh.rows(output / f'{route}.stacks.log')
                            if row['event'] == 'runner-attempt'] for route in receipts}
        selectors_equal = (len(results) == 2 and
            results['sealed']['selected_test_ids'] == results['live']['selected_test_ids'])
        attempts_valid = all(attempts[route] and all(
            a['selected_test_ids'] == a['collected_test_ids'] == results.get(route, {}).get('selected_test_ids')
            and a['deadline_seconds'] == (
                max(2 * a['deadline_input']['selected_sum_seconds'] + 1, 5)
                if a['deadline_input']['selected_sum_seconds'] is not None else None)
            for a in attempts[route]) for route in receipts)
        probe.write(output / 'timing.json', dict(kind='two-cell-fresh-selected-control-and-mutant',
            source=evidence.PINNED, run_id=os.environ.get('GITHUB_RUN_ID'),
            plan_seal=evidence.verify_gate(gate)[0].seal,
            full_shard_completion=False, historical_parity_established=False,
            results=results, attempts=attempts, execution=receipts,
            ordered_selectors_equal=selectors_equal, attempts_valid=attempts_valid))
        evidence.require(selectors_equal and attempts_valid
                         and all(r['returncode'] == 0 for r in receipts.values()),
                         'incomplete timing cells; retain partial evidence')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--inputs', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--local', action='store_true', help='explicit local evidence, never hosted parity')
    parser.add_argument('--cell', choices=('sealed', 'live'), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.cell:
        cell(args.root, args.inputs, args.output, args.cell)
    else:
        run(args.root, args.inputs, args.output, not args.local)


if __name__ == '__main__':
    main()
