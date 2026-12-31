"""Import-state regressions run in fresh interpreters, not a preloaded suite."""
import json
from pathlib import Path
import shutil
import sys

import pytest


EVIDENCE = Path(__file__).resolve().parents[2] / 'docs/evidence/df43e8da-import-state'


def describe_metadata_import_restoration():
    @pytest.mark.parametrize('preload', [False, True])
    def it_keeps_nested_examples_and_distribution_discovery(pytester, preload):
        for source in (EVIDENCE / 'fixture').glob('*'):
            if source.is_file():
                shutil.copyfile(source, pytester.path / source.name)
        result = pytester.run(sys.executable, str(EVIDENCE / 'observe.py'),
                              *(['--preload'] if preload else []), timeout=30)
        assert result.ret == 0
        observed = json.loads((pytester.path / 'observations.json').read_text())
        expected = [f'test_calc.py::describe_outer::describe_nested::it_increases[{v}]'
                    for v in (1, 2)]
        sessions = observed['sessions']
        assert len(sessions) == 3
        identities = set()
        for session in sessions:
            assert session['error'] is None
            assert session['passed'] == expected
            state = session['state']
            assert state['describe_entrypoints'] == ['pytest-describe']
            assert state['stdlib_resolver'] == (not preload)
            assert state['backport_resolvers'] == observed['initial']['backport_resolvers']
            identities.add(state['backport_identity'])
        assert None not in identities
        assert len(identities) == 1

    def it_preserves_the_raw_resolver_even_after_a_crash(monkeypatch, tmp_path):
        from importlib.machinery import PathFinder
        from pytest_leela.runner import InnerSession, ProjectModuleScope

        descriptor = vars(PathFinder)['find_distributions']
        def crash(*args, **kwargs):
            delattr(PathFinder, 'find_distributions')
            raise RuntimeError('synthetic crash')

        monkeypatch.setattr(pytest, 'main', crash)
        session = InnerSession(None, None, str(tmp_path), ProjectModuleScope(str(tmp_path)))
        session.run()
        assert session.crash == 'pytest crashed: RuntimeError: synthetic crash'
        assert vars(PathFinder)['find_distributions'] is descriptor

    def it_keeps_explicit_mutant_selection_and_kills(pytester):
        # Negative characterization: this full-plugin example did not show a
        # verdict change on e88b612, even though isolated sessions collapsed.
        for source in (EVIDENCE / 'fixture').glob('*'):
            if source.is_file():
                shutil.copyfile(source, pytester.path / source.name)
        result = pytester.run(sys.executable, str(EVIDENCE / 'observe.py'),
                              '--leela', timeout=30)
        assert result.ret == 0
        observed = json.loads((pytester.path / 'observations.json').read_text())
        assert observed['exit'] == 0
        assert len(observed['selections']) == len(observed['results']) == 4
        expected = [f'test_calc.py::describe_outer::describe_nested::it_increases[{v}]'
                    for v in (1, 2)]
        for selection, verdict in zip(observed['selections'], observed['results'], strict=True):
            assert selection['chosen'] == expected
            assert verdict['killed']
            assert verdict['error'] is None
            assert verdict['tests_run'] > 0
            assert set(verdict['test_ids_run']) <= set(expected)
            assert verdict['killing_test'] in expected
