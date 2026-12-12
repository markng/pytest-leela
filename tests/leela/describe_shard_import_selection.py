"""Import-time fallback must be compatible with the self-hosted selection."""

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[2]


def _probe(tmp_path, source, cwd):
    script = tmp_path / "probe.py"
    script.write_text(textwrap.dedent(source))
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"),
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               PYTEST_PLUGINS="pytest_describe.plugin")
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
            assert result["status"] == "error"
            assert result["error"] == "pytest exited with INTERNAL_ERROR"
            assert result["tests_run"] == 0 and result["killer"] is None
            assert result["verified"] is None
        else:
            assert result["status"] == "killed" and result["error"] is None, result
            assert result["tests_run"] == 1
            assert result["killer"] == result["verified"] == (
                "test_contract.py::describe_import_contract::it_does_not_run_the_cli"
            )


def describe_self_hosted_shard_selection():
    def it_collects_broader_callers_before_testing_the_mutated_import_contract(tmp_path):
        result = _probe(tmp_path, '''\
            import json
            from pathlib import Path
            from pytest_leela.ast_analysis import find_mutation_points
            from pytest_leela.models import Mutant
            from pytest_leela.runner import ProjectModuleScope, run_control, run_tests_for_mutant
            from pytest_leela.engine import Engine  # already loaded in self-hosting
            target = Path("src/pytest_leela/shard.py").resolve()
            source = target.read_text()
            point, = [p for p in find_mutation_points(source, str(target), "pytest_leela.shard")
                      if p.original_op == "Eq" and source.splitlines()[p.lineno - 1].strip()
                      == 'if __name__ == "__main__":']
            # Include every module that previously imported shard at collection.
            # -x stops at a real failure; collection still visits all files.
            ids = ["tests/leela/test_shard_import.py::describe_shard_import_contract::it_does_not_parse_cli_arguments",
                   "tests/leela/test_plan_validation.py",
                   "tests/leela/test_shard_guards.py",
                   "tests/leela/test_shard_session_receipts.py",
                   "tests/leela/test_timeout_events.py::describe_shards_accept_old_and_new_deadlines",
                   "tests/leela/test_shard_receipt_outcomes.py"]
            scope = ProjectModuleScope()
            control = run_control(ids, None, frozenset(), scope)
            result = run_tests_for_mutant(Mutant(point, "NotEq", 0),
                {"pytest_leela.shard": source}, {"pytest_leela.shard": str(target)},
                test_ids=ids, scope=scope)
            print(json.dumps({"control_exit": int(control.exit_code),
                "control_failures": control.failures(), "status": result.status,
                "error": result.error, "tests_run": result.tests_run,
                "killer": result.killing_test, "verified": result.verified_killing_test}))
        ''', ROOT)
        assert result["control_exit"] == 0 and result["control_failures"] == []
        assert result["status"] == "killed" and result["error"] is None, result
        assert result["tests_run"] == 1
        assert result["killer"] == result["verified"] == (
            "tests/leela/test_shard_import.py::describe_shard_import_contract::it_does_not_parse_cli_arguments"
        )
