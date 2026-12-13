"""Retained package initializers participate in registry dependency closure."""

import importlib
import sys
import types

from pytest_leela.runner import ProjectModuleScope, _clear_user_modules_fast


def describe_registry_ancestor_closure():
    def it_expands_ancestors_but_reloads_cached_siblings(tmp_path, monkeypatch):
        files = {
            "_closure_app/__init__.py": "",
            "_closure_app/models.py": "from _closure_bridge.marker import marker\n",
            "_closure_bridge/__init__.py": (
                "from _closure_state import Position\n"
                "def cached_import():\n"
                "    from . import nested\n"
                "    return nested\n"
            ),
            "_closure_bridge/marker.py": "def marker(): return True\n",
            "_closure_bridge/nested/__init__.py": "from _closure_leaf import Kind\n",
            "_closure_bridge/mutable.py": "VALUES = []\n",
            "_closure_state.py": "class Position: pass\n",
            "_closure_leaf.py": "class Kind: pass\n",
            "_closure_unrelated.py": "VALUES = []\n",
        }
        for name, source in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
        monkeypatch.syspath_prepend(str(tmp_path))
        before = set(sys.modules)
        try:
            models = importlib.import_module("_closure_app.models")
            bridge = importlib.import_module("_closure_bridge")
            nested = bridge.cached_import()
            mutable = importlib.import_module("_closure_bridge.mutable")
            unrelated = importlib.import_module("_closure_unrelated")
            mutable.VALUES.append("stale")
            unrelated.VALUES.append("stale")
            # Never expand installed references to unrelated project modules.
            external = types.ModuleType("_closure_external")
            external.__file__ = str(tmp_path / "site-packages/external.py")
            external.unrelated = unrelated
            monkeypatch.setitem(sys.modules, external.__name__, external)
            models.external = external
            monkeypatch.setattr(
                "pytest_leela.runner._django_registry_module_names",
                lambda: frozenset({models.__name__}),
            )
            known = ProjectModuleScope(str(tmp_path)).module_names()
            assert known == frozenset({mutable.__name__, unrelated.__name__})
            position, kind = bridge.Position, nested.Kind
            for _ in range(2):
                _clear_user_modules_fast(known)
                new_mutable = importlib.import_module(mutable.__name__)
                new_unrelated = importlib.import_module(unrelated.__name__)
                assert new_mutable is not mutable
                assert new_unrelated is not unrelated
                assert new_mutable.VALUES == new_unrelated.VALUES == []
                assert importlib.import_module("_closure_bridge") is bridge
                assert bridge.Position is position
                assert bridge.cached_import() is nested
                assert nested.Kind is kind
                mutable, unrelated = new_mutable, new_unrelated
        finally:
            for name in set(sys.modules) - before:
                if name.startswith("_closure_"):
                    sys.modules.pop(name, None)

    def it_preserves_registered_model_identity_after_native_coverage(tmp_path):
        import os
        from pathlib import Path
        import subprocess

        import pytest

        pytest.importorskip("django")
        files = {
            "settings.py": (
                "SECRET_KEY = 'synthetic-only'\n"
                "INSTALLED_APPS = ['demoapp']\n"
                "DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', "
                "'NAME': ':memory:'}}\n"
            ),
            "pytest.ini": "[pytest]\nDJANGO_SETTINGS_MODULE = settings\n",
            "demoapp/__init__.py": "",
            "demoapp/models.py": (
                "from django.db import models\n"
                "from bridge.marker import marker\n"
                "class SyntheticRow(models.Model):\n"
                "    present = models.BooleanField(default=marker)\n"
            ),
            "bridge/__init__.py": (
                "from state import Position\n"
                "def position(): return Position()\n"
            ),
            "bridge/marker.py": "def marker(): return True\n",
            "state.py": "class Position: pass\n",
            "test_identity.py": (
                "from bridge import position\nfrom state import Position\n"
                "def describe_registry_identity():\n"
                "    def it_preserves_identity():\n"
                "        assert type(position()) is Position\n"
            ),
            "replay.py": '''
from pathlib import Path
import pytest
from pytest_leela.coverage_tracker import collect_coverage
from pytest_leela.runner import ProjectModuleScope, run_baseline
for _ in range(2):
    assert pytest.main(['-q', 'test_identity.py']) == 0
coverage = collect_coverage([str(Path('state.py').resolve())],
                            test_node_ids=['test_identity.py'])
assert len(coverage.test_times) == 1
scope = ProjectModuleScope()
known = scope.module_names()
for snapshot in (None, known):
    baseline = run_baseline(['test_identity.py'], None, snapshot, scope)
    assert baseline.error() is None, baseline
    assert baseline.failures() == [], baseline
print('native coverage and both baseline eviction paths passed')
''',
        }
        for name, source in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        env["PYTEST_PLUGINS"] = "pytest_django.plugin,pytest_describe.plugin"
        result = subprocess.run(
            [sys.executable, "replay.py"], cwd=tmp_path, env=env,
            capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "both baseline eviction paths passed" in result.stdout
