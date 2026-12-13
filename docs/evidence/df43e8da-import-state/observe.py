"""Run from a copy of fixture; each invocation must use a fresh interpreter."""
import dataclasses
import importlib.metadata
from importlib.machinery import PathFinder
import json
from pathlib import Path
import sys

import pytest
from pytest_leela import engine
from pytest_leela.runner import InnerSession, ProjectModuleScope

if '--preload' in sys.argv:
    import importlib_metadata


def state():
    package = sys.modules.get('importlib_metadata')
    return {
        'stdlib_resolver': hasattr(PathFinder, 'find_distributions'),
        'backport_identity': id(package) if package else None,
        'backport_resolvers': [id(f) for f in sys.meta_path
                              if type(f).__module__ == 'importlib_metadata'],
        'describe_entrypoints': [ep.name for ep in
            importlib.metadata.entry_points(group='pytest11') if ep.value == 'pytest_describe.plugin'],
    }


observed = {'versions': {n: importlib.metadata.version(n) for n in
    ('pytest', 'pytest-describe', 'importlib-metadata')},
    'initial': state(), 'sessions': [], 'selections': [], 'results': []}
if '--leela' in sys.argv:
    select = engine.Engine._tests_for
    run = engine.run_tests_for_mutant

    def selecting(mutant, coverage, nodeids):
        chosen = select(mutant, coverage, nodeids)
        observed['selections'].append({'mutant': dataclasses.asdict(mutant), 'chosen': chosen})
        return chosen

    def running(*args, **kwargs):
        result = run(*args, **kwargs)
        observed['results'].append(dataclasses.asdict(result))
        return result

    engine.Engine._tests_for = staticmethod(selecting)
    engine.run_tests_for_mutant = running
    observed['exit'] = int(pytest.main(['-q', '--leela', '--target=calc.py',
                                       '--leela-jsonl=events.jsonl']))
else:
    for _ in range(3):
        session = InnerSession(None, None, '.', ProjectModuleScope(), exitfirst=False).run()
        observed['sessions'].append({'passed': session.collector.passed,
                                    'error': session.error(), 'state': state()})
Path('observations.json').write_text(json.dumps(observed, indent=2) + '\n')
print(json.dumps(observed, indent=2))
