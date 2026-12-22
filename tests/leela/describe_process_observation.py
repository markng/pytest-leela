"""Conservative process observation: no transport or schema additions."""

import json
import multiprocessing
from multiprocessing.process import BaseProcess
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant, RunResult
from pytest_leela.process_observation import observe_processes
from pytest_leela.runner import InnerSession, ProjectModuleScope


def describe_process_observation():
    def it_is_inactive_outside_the_scope_and_restores_after_exceptions():
        original_start = BaseProcess.start
        sys.audit("subprocess.Popen", "not retained")
        with pytest.raises(RuntimeError):
            with observe_processes() as first:
                sys.audit("subprocess.Popen", "private argument")
                raise RuntimeError("stop")
        assert BaseProcess.start is original_start
        before = first.error()
        assert "subprocess.Popen" in before
        assert "private argument" not in before
        sys.audit("os.fork")
        assert first.error() == before
        with observe_processes() as second:
            assert second.error() is None
        assert second.error() is None

    def it_observes_launches_in_threads_and_nested_scopes():
        with observe_processes() as outer:
            with observe_processes() as inner:
                thread = threading.Thread(target=lambda: sys.audit("subprocess.Popen"))
                thread.start()
                thread.join()
            assert inner.error() is not None
            assert outer.error() is not None
            before = inner.error()
            sys.audit("os.system")
            assert inner.error() == before
            assert "os.system" in outer.error()

    def it_ignores_nonprocess_events_and_inherited_observers(monkeypatch):
        with observe_processes() as observation:
            sys.audit("open", "not retained")
            assert observation.error() is None
            monkeypatch.setattr(os, "getpid", lambda: observation.pid + 1)
            sys.audit("os.fork")
        assert observation.error() is None

    @pytest.mark.parametrize("event", [
        "subprocess.Popen", "os.fork", "os.forkpty", "os.posix_spawn", "os.system",
        "os.exec", "os.spawn",
    ])
    def it_recognizes_public_process_audit_events_without_arguments(event):
        with observe_processes() as observation:
            sys.audit(event)
        assert event in observation.error()


def describe_process_verdict():
    @pytest.mark.parametrize("outcome", ["pass", "failure", "timeout", "crash", "no_tests"])
    def it_only_changes_otherwise_surviving_results(tmp_path, outcome):
        source = "def value():\n    return 1 + 2\n"
        path = str(tmp_path / "subject.py")
        point, = [p for p in find_mutation_points(source, path, "subject") if p.original_op == "Add"]
        mutant = Mutant(point, "Sub", 701)
        session = InnerSession(None, None, None, ProjectModuleScope(str(tmp_path)))
        with observe_processes() as observation:
            sys.audit("subprocess.Popen")
        session.process_observation = observation
        session.collector.total = 0 if outcome == "no_tests" else 1
        session.collector.passed = [] if outcome == "no_tests" else ["example"]
        if outcome == "failure":
            session.collector.failed = ["assertion"]
        elif outcome == "timeout":
            session.timed_out.set()
        elif outcome == "crash":
            session.crash = "existing crash diagnostic"
        result = session.result_for(mutant)
        if outcome in ("failure", "timeout"):
            assert result.killed
            assert result.killing_test == ("assertion" if outcome == "failure" else "<timeout>")
            assert result.error is None
        else:
            assert result.status == "error"
            expected = {"pass": "child mutation visibility unverified:",
                        "crash": "existing crash diagnostic", "no_tests": "no tests ran"}
            assert result.error.startswith(expected[outcome])
        if outcome == "pass":
            run = RunResult([path], 1, 1, 0, [result], 0.0)
            assert run.errors == [result]
            assert run.survived == []
            assert run.mutants_scored == 0
            assert run.mutation_score == 0.0


# Observe actual default startup, particularly forkserver/spawn on Python 3.14,
# without setting the global start method or forcing fork. Use a fresh worker
# so multiprocessing's persistent forkserver/resource tracker cannot hide launches.
def describe_multiprocessing_boundary():
    @pytest.mark.parametrize("method", ["default", *multiprocessing.get_all_start_methods()])
    def it_observes_the_actual_start_method_and_cold_source_oracle(tmp_path, method):
        target = tmp_path / "subject.py"
        source = "def value():\n    return 10\n"
        target.write_text(source)
        driver = tmp_path / "driver.py"
        driver.write_text('''
import json, multiprocessing, sys
import subject
from pytest_leela.process_observation import observe_processes


def child(queue):
    queue.put(subject.value())


if __name__ == "__main__":
    method, hot = sys.argv[1:]
    context = multiprocessing.get_context(None if method == "default" else method)
    if hot == "yes":
        subject.value = lambda: -10
    results = []
    # Second launch must also be observed with an already-running forkserver.
    for _ in range(2):
        with observe_processes() as observation:
            queue = context.Queue()
            process = context.Process(target=child, args=(queue,))
            process.start()
            value = queue.get(timeout=10)
            process.join(timeout=10)
            assert not process.is_alive()
            assert process.exitcode == 0
            queue.close()
            queue.join_thread()
        assert observation.error() is not None
        results.append(value)
    assert results[0] == results[1]
    print(json.dumps({"method": context.get_start_method(), "value": value,
                      "error": observation.error()}))
''')
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
                   PYTHONPATH=os.pathsep.join([str(tmp_path), str(Path(__file__).resolve().parents[2] / "src")]))
        def execute(hot):
            completed = subprocess.run([sys.executable, str(driver), method, hot],
                                       env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
            assert completed.returncode == 0, completed.stdout + completed.stderr
            result = json.loads(completed.stdout)
            assert result["error"].startswith("child mutation visibility unverified:")
            return result

        baseline = execute("no")
        assert baseline["value"] == 10
        hot = execute("yes")
        assert hot["method"] == baseline["method"]
        assert hot["value"] == (-10 if hot["method"] == "fork" else 10)
        target.write_text(source.replace("10", "-10"))
        assert execute("no")["value"] == -10
        target.write_text(source)
        assert execute("no")["value"] == 10
        if method == "default" and sys.version_info[:2] == (3, 14) and sys.platform == "linux":
            assert baseline["method"] in ("forkserver", "spawn")


def describe_child_result_reporting():
    @pytest.mark.parametrize("fail_on_error", [False, True])
    def it_uses_existing_error_reporting_without_changing_event_schema(pytester, fail_on_error):
        pytester.makepyfile(
            subject="def value():\n    return 1 + 2\n",
            test_subject="""
import subprocess, sys
import subject

def describe_subject():
    def it_checks_child():
        # Parent coverage is not proof of child execution.
        subject.value()
        child = subprocess.run([sys.executable, "-c",
            "import subject; print(subject.value())"],
            capture_output=True, text=True, check=True)
        assert child.stdout == "3\\n"
""",
        )
        args = ["--leela", "--target", "subject.py", "--leela-jsonl", "events.jsonl",
                "--leela-html", "report.html"]
        pytester.makepyprojecttoml(
            "[tool.pytest-leela]\nfail_on_error = " + str(fail_on_error).lower() + "\n"
        )
        result = pytester.runpytest_subprocess(*args)
        assert result.ret == (1 if fail_on_error else 0)
        assert "child mutation visibility unverified:" in result.stdout.str()
        assert "SURVIVED" not in result.stdout.str()
        assert "excluded from the score" in result.stdout.str()
        records = [json.loads(row) for row in (pytester.path / "events.jsonl").read_text().splitlines()]
        assert records
        assert all(record["schema_version"] == 2 and record["verdict"] == "error" for record in records)
        assert all(set(record) == {"schema_version", "mutant_id", "file_path", "module_name",
                                  "lineno", "col_offset", "original_op", "replacement_op",
                                  "verdict", "wall_time_seconds"} for record in records)
        report = (pytester.path / "report.html").read_text()
        assert "errors (not scored)" in report
        data_line = next(line for line in report.splitlines() if line.startswith("window.LEELA_DATA = "))
        data = json.loads(data_line.removeprefix("window.LEELA_DATA = ").removesuffix(";"))
        assert data["summary"]["errors"] == len(records)
        assert data["summary"]["survived"] == 0
        assert data["summary"]["mutation_score"] == 0
        for mutant in data["files"]["subject.py"]["mutants"]:
            assert mutant["status"] == "error"
            assert mutant["error"].startswith("child mutation visibility unverified:")
