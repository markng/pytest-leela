"""Import-time fallback must be compatible with the self-hosted selection."""

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[2]


def _probe(tmp_path, source, cwd, *, autoload=False):
    script = tmp_path / "probe.py"
    script.write_text(textwrap.dedent(source))
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"),
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               PYTEST_PLUGINS="pytest_describe.plugin")
    if autoload:
        env.pop("PYTEST_DISABLE_PLUGIN_AUTOLOAD", None)
        env.pop("PYTEST_PLUGINS", None)
    completed = subprocess.run([sys.executable, str(script)], cwd=cwd, env=env,
                               capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return json.loads(completed.stdout.splitlines()[-1])


def describe_import_time_collection_boundary():
    @pytest.mark.parametrize("eager", [True, False], ids=["collection", "call"])
    def it_preserves_errors_but_can_test_a_call_time_import(tmp_path, eager):
        (tmp_path / "guard.py").write_text('''\
def main():
    raise SystemExit(2)

if __name__ == "__main__":
    main()
''')
        (tmp_path / "test_contract.py").write_text('''\
import importlib
import pytest

def describe_import_contract():
    def it_does_not_run_the_cli():
        try:
            module = importlib.import_module("guard")
        except SystemExit as exc:
            pytest.fail(f"CLI ran on import: {exc.code}")
        assert callable(module.main)
''')
        (tmp_path / "test_consumer.py").write_text(
            ("import guard\n" if eager else "") + '''\
def describe_consumer():
    def it_has_a_main():
        import guard
        assert callable(guard.main)
''')
        result = _probe(tmp_path, '''\
            import json
            import sys
            from pathlib import Path
            from pytest_leela.ast_analysis import find_mutation_points
            from pytest_leela.models import Mutant
            from pytest_leela.runner import ProjectModuleScope, run_control, run_tests_for_mutant
            sys.path.insert(0, str(Path.cwd()))
            target = Path("guard.py").resolve()
            source = target.read_text()
            point, = find_mutation_points(source, str(target), "guard")
            ids = ["test_contract.py::describe_import_contract::it_does_not_run_the_cli",
                   "test_consumer.py::describe_consumer::it_has_a_main"]
            scope = ProjectModuleScope()
            control = run_control(ids, None, frozenset(), scope)
            result = run_tests_for_mutant(Mutant(point, "NotEq", 0),
                {"guard": source}, {"guard": str(target)}, test_ids=ids, scope=scope)
            print(json.dumps({"control_exit": int(control.exit_code),
                "control_total": control.collector.total, "status": result.status,
                "error": result.error, "tests_run": result.tests_run,
                "killer": result.killing_test, "verified": result.verified_killing_test}))
        ''', tmp_path)
        assert result["control_exit"] == 0 and result["control_total"] == 2
        if eager:
            assert result["status"] == "error", result
            # pytest 7 reports this as collection failure; current pytest
            # aborts with INTERNAL_ERROR. Neither may enter causal recurrence.
            assert result["error"] in (
                "pytest exited with INTERNAL_ERROR",
                "SystemExit during collection (2)",
            ), result
            assert result["tests_run"] == 0 and result["killer"] is None
            assert result["verified"] is None
        else:
            assert result["status"] == "killed" and result["error"] is None, result
            assert result["tests_run"] == 1
            assert result["killer"] == result["verified"] == (
                "test_contract.py::describe_import_contract::it_does_not_run_the_cli"
            )


def describe_self_hosted_shard_selection():
    def it_collects_the_full_hosted_selection_with_all_targets_evicted(tmp_path):
        result = _probe(tmp_path, '''\
            import contextlib
            import glob
            import io
            import json
            from pathlib import Path
            import pytest
            from pytest_leela.ast_analysis import find_mutation_points
            from pytest_leela.models import Mutant
            from pytest_leela.runner import ProjectModuleScope, run_control, run_tests_for_mutant

            class Selection:
                def pytest_collection_finish(self, session):
                    self.ids = [item.nodeid for item in session.items]

            selection = Selection()
            with contextlib.redirect_stdout(io.StringIO()):
                collected = pytest.main(["--collect-only", "-q"], plugins=[selection])
            assert collected == 0
            # Match the hosted sorted target glob, not a shard-only finder.
            # benchmark -> engine and plugin -> shard must be reimported,
            # rather than accidentally kept warm by the probe.
            files = {"pytest_leela." + Path(f).stem: str(Path(f).resolve())
                     for f in sorted(glob.glob("src/pytest_leela/*.py"))
                     if not f.endswith("__init__.py")}
            sources = {module: Path(file).read_text() for module, file in files.items()}
            target = files["pytest_leela.shard"]
            source = sources["pytest_leela.shard"]
            point, = [p for p in find_mutation_points(source, target, "pytest_leela.shard")
                      if p.original_op == "Eq" and source.splitlines()[p.lineno - 1].strip()
                      == 'if __name__ == "__main__":']
            contract = ("tests/leela/test_shard_import.py::describe_shard_import_contract"
                        "::it_does_not_parse_cli_arguments")
            assert contract in selection.ids
            scope = ProjectModuleScope()
            control = run_control([contract], None, frozenset(), scope)
            result = run_tests_for_mutant(Mutant(point, "NotEq", 1198), sources, files,
                test_ids=selection.ids, scope=scope, optimize_order=True,
                preferred_test=contract)
            print(json.dumps({"control_exit": int(control.exit_code),
                "control_failures": control.failures(), "status": result.status,
                "error": result.error, "tests_run": result.tests_run,
                "killer": result.killing_test, "verified": result.verified_killing_test,
                "selected": len(selection.ids), "targets": sorted(files)}))
        ''', ROOT, autoload=True)
        assert result["control_exit"] == 0 and result["control_failures"] == []
        assert result["selected"] > 1000
        assert {
            "pytest_leela.engine", "pytest_leela.plugin", "pytest_leela.benchmark"
        } <= set(result["targets"])
        assert result["status"] == "killed" and result["error"] is None, result
        assert result["tests_run"] == 1
        assert result["killer"] == result["verified"] == (
            "tests/leela/test_shard_import.py::describe_shard_import_contract::it_does_not_parse_cli_arguments"
        )
