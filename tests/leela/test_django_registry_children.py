"""Registry retention must not pin automatically attached test children."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("snapshot", ["serial", False, True], ids=["serial", "full", "precomputed"])
def test_registry_package_does_not_keep_stale_test_from_import(tmp_path, snapshot):
    pytest.importorskip("django")
    app = tmp_path / "registry_app"
    app.mkdir()
    (app / "__init__.py").write_text("from . import helpers\n")
    (app / "helpers.py").write_text("class Mixin:\n    pass\n")
    (app / "models.py").write_text(
        "import registry_app\n"
        "from django.db import models\n"
        "class Record(registry_app.helpers.Mixin, models.Model):\n"
        "    pass\n"
    )
    (app / "workflow.py").write_text("def manifest():\n    return 'ready'\n")
    tests = app / "tests"
    tests.mkdir()
    (tests / "__init__.py").write_text("")
    (tests / "test_manifest.py").write_text(
        "from registry_app.workflow import manifest\n"
        "def test_manifest():\n    assert manifest() == 'ready'\n"
    )
    driver = tmp_path / "replay.py"
    driver.write_text('''
import importlib
from pathlib import Path
import sys
from django.conf import settings
settings.configure(INSTALLED_APPS=["registry_app"], SECRET_KEY="synthetic")
import django
django.setup()
from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.runner import ProjectModuleScope, run_baseline, run_tests_for_mutant
import registry_app
from registry_app.models import Record
from registry_app.helpers import Mixin
# Match outer collection: Python attaches both tests and test_manifest to
# their parents; test_manifest holds the original from-import function.
test_module = importlib.import_module("registry_app.tests.test_manifest")
if sys.argv[1] == "serial":
    import pytest
    raise SystemExit(pytest.main(["--leela", "--target", "registry_app/workflow.py", "-q"]))
scope = ProjectModuleScope()
known = scope.module_names() if sys.argv[1] == "True" else None
baseline = run_baseline(None, "registry_app/tests", known, scope)
assert baseline.error() is None and not baseline.failures(), baseline
path = Path("registry_app/workflow.py").resolve()
source = path.read_text()
point, = [p for p in find_mutation_points(source, str(path), "registry_app.workflow")
          if p.node_type == "Return"]
mutant = Mutant(point, "None", 0)
for attempt in range(2):
    result = run_tests_for_mutant(
        mutant, {"registry_app.workflow": source}, {"registry_app.workflow": str(path)},
        test_dir="registry_app/tests", scope=scope, known_user_modules=known,
    )
    assert result.status == "killed" and result.error is None, (attempt, result)
    assert result.tests_run == 1, result
    # Registry, initializer dependency and package/model cycle keep identity.
    assert importlib.import_module("registry_app") is registry_app
    assert importlib.import_module("registry_app.models").Record is Record
    assert registry_app.helpers.Mixin is Mixin
    assert issubclass(Record, Mixin)
print("baseline passed; exact return-to-None killed twice; registry identity intact")
''')
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    result = subprocess.run(
        [sys.executable, str(driver), str(snapshot)], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    if snapshot == "serial":
        assert "100.0%" in result.stdout, result.stdout
    else:
        assert "exact return-to-None killed twice" in result.stdout


@pytest.mark.parametrize(
    "initializer",
    [
        "from . import child\n",
        "import _registry_edges.child\n",
        "from .child import Mixin\n",
        "from . import child as dependency\n",
        'from importlib import import_module\nimport_module(".child", __name__)\n',
    ],
)
def test_initializer_dependencies_still_keep_child_identity(tmp_path, monkeypatch, initializer):
    import importlib

    from pytest_leela.runner import _referenced_closure

    package = tmp_path / "_registry_edges"
    package.mkdir()
    (package / "__init__.py").write_text(initializer)
    (package / "child.py").write_text("class Mixin:\n    pass\n")
    (package / "mutable.py").write_text("VALUE = 1\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        parent = importlib.import_module("_registry_edges")
        child = importlib.import_module("_registry_edges.child")
        importlib.import_module("_registry_edges.mutable")
        pinned = _referenced_closure(
            frozenset({parent.__name__}),
            {"_registry_edges.child", "_registry_edges.mutable"},
        )
        assert pinned == {"_registry_edges", "_registry_edges.child"}
        assert parent.child is child
    finally:
        for name in list(sys.modules):
            if name == "_registry_edges" or name.startswith("_registry_edges."):
                sys.modules.pop(name, None)


def test_unavailable_initializer_source_retains_dependencies(monkeypatch):
    import types

    from pytest_leela.runner import _referenced_closure

    parent = types.ModuleType("_unavailable_registry_package")
    parent.__path__ = []
    child = types.ModuleType(parent.__name__ + ".child")
    parent.child = child
    monkeypatch.setitem(sys.modules, parent.__name__, parent)
    monkeypatch.setitem(sys.modules, child.__name__, child)
    assert _referenced_closure(frozenset({parent.__name__}), {child.__name__}) == {
        parent.__name__, child.__name__,
    }
