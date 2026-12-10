"""Exercise debugger startup without a warm outer pytest masking imports."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("precomputed", [False, True], ids=["full", "precomputed"])
@pytest.mark.parametrize("django", [False, True], ids=["plain", "django"])
def test_cold_debugger_preserves_main_not_project_dependencies(tmp_path, precomputed, django):
    if django:
        pytest.importorskip("django")
    (tmp_path / "workflow.py").write_text("def manifest():\n    return 'ready'\n")
    (tmp_path / "test_workflow.py").write_text(
        "from workflow import manifest\n"
        "def test_manifest():\n    assert manifest() == 'ready'\n"
    )
    # Newer CPython versions load rlcompleter lazily; exercise the same real
    # stdlib dependency during configuration on every supported interpreter.
    (tmp_path / "conftest.py").write_text(
        "def pytest_configure(config):\n"
        "    assert config.pluginmanager.hasplugin('debugging')\n"
        "    import pdb\n"
        "    import rlcompleter\n"
    )
    driver = tmp_path / "replay.py"
    driver.write_text('''
import importlib
from pathlib import Path
import sys
if sys.argv[2] == "True":
    from django.conf import settings
    settings.configure(INSTALLED_APPS=[], SECRET_KEY="synthetic")
    import django
    django.setup()
from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.runner import (
    ProjectModuleScope, precompute_user_modules, run_baseline, run_tests_for_mutant,
)
import workflow
# Real interpreter-created main, located inside the project, referencing a
# mutable project module: keeping main must not retain that dependency.
main = sys.modules["__main__"]
assert main.__file__ == __file__
assert "pdb" not in sys.modules and "rlcompleter" not in sys.modules
scope = ProjectModuleScope()
known = precompute_user_modules(scope) if sys.argv[1] == "True" else None
baseline = run_baseline(None, "test_workflow.py", known, scope)
assert baseline.error() is None and not baseline.failures(), baseline.error()
assert baseline.collector.passed == ["test_workflow.py::test_manifest"]
assert sys.modules["__main__"] is main
# The real debugging plugin was enabled and performed its cold imports.
assert "pdb" in sys.modules and "rlcompleter" in sys.modules
assert "__main__" not in scope.module_names()
assert known is None or "__main__" not in known
assert "workflow" not in sys.modules
assert importlib.import_module("workflow") is not workflow
path = Path("workflow.py").resolve()
source = path.read_text()
point, = [p for p in find_mutation_points(source, str(path), "workflow")
          if p.node_type == "Return"]
for attempt in range(2):
    result = run_tests_for_mutant(
        Mutant(point, "None", 0), {"workflow": source}, {"workflow": str(path)},
        test_dir="test_workflow.py", scope=scope, known_user_modules=known,
    )
    assert result.status == "killed" and result.error is None, (attempt, result)
    assert result.tests_run == 1, result
    assert sys.modules["__main__"] is main
print("cold debugger baseline passed; mutation killed twice; main identity intact")
''')
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    # Fresh interpreter; ambient options/plugins cannot disable or warm pdb.
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("PYTEST_PLUGINS", None)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    result = subprocess.run(
        [sys.executable, str(driver), str(precomputed), str(django)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "cold debugger baseline passed" in result.stdout
