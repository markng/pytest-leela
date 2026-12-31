"""Timeout classification, historical readers, and real CLI deadlines."""

# Import shard inside examples/helpers, not during collection: an import-time
# guard mutant must reach the call-phase contract, not abort the selected suite.

import io
import json
import sys
from unittest.mock import patch

import pytest

from pytest_leela.models import Mutant, MutantTiming, MutationPoint
from pytest_leela.mutant_events import write_mutant_event
from pytest_leela.runner import InnerSession, ProjectModuleScope


@pytest.mark.parametrize("observed_failure", [False, True])
@pytest.mark.parametrize("crash", [None, "pytest crashed: SystemExit: deadline"])
def test_deadline_preserves_observed_call_failure(observed_failure, crash):
    point = MutationPoint("/source/subject.py", "subject", 2, 4, "BinOp", "Add", None)
    mutant = Mutant(point, "Sub", 64)
    session = InnerSession(None, None, None, ProjectModuleScope())
    session.elapsed = 6.03
    session.collector.total = 1
    session.crash = crash
    session.timed_out.set()
    if observed_failure:
        session.collector.failed.append("test_subject.py::test_value")
    result = session.result_for(mutant)
    assert result.status == "killed" and result.error is None
    assert result.killing_test == (
        "test_subject.py::test_value" if observed_failure else "<timeout>"
    )
    assert result.killing_tests == [result.killing_test]
    assert result.verified_killing_test is None
    if observed_failure:
        assert result.test_ids_run == [result.killing_test]


def describe_engine_timeout_observation():
    @pytest.mark.parametrize("observe", [False, True])
    @pytest.mark.parametrize("outcome", ["timeout", "assertion", "assertion_then_timeout"])
    def it_does_not_change_results(tmp_path, observe, outcome):
        from pytest_leela.engine import Engine
        target = tmp_path / "subject.py"
        target.write_text("def value():\n    return True\n")
        nodeid = "test_subject.py::test_value"
        events = []

        def run_pytest(session):
            session.collector.total = 1
            if outcome != "timeout":
                session.collector.failed.append(nodeid)
            if outcome != "assertion":
                session.timed_out.set()

        with (
            patch.object(Engine, "_check_baseline"),
            patch.object(InnerSession, "_run_pytest", run_pytest),
        ):
            run = Engine(use_coverage=False).run(
                [str(target)], test_node_ids=[nodeid],
                on_mutant_timing=events.append if observe else None,
            )
        result, = run.results
        assert result.killed and result.error is None
        assert run.killed == 1 and run.mutation_score == 100
        assert result.killing_test == ("<timeout>" if outcome == "timeout" else nodeid)
        if not observe:
            assert events == [] and result.wall_time_seconds is None
            return
        timing, = events
        assert timing.status == "killed"  # Existing observer/scoring contract.
        assert timing.timed_out == (outcome == "timeout")
        stream = io.StringIO()
        write_mutant_event(stream, timing)
        row = json.loads(stream.getvalue())
        assert row["verdict"] == ("timeout" if outcome == "timeout" else "killed")
        assert row["wall_time_seconds"] == result.wall_time_seconds


@pytest.mark.parametrize("verdict", ["killed", "survived", "error", "timeout"])
def test_jsonl_versioned_field_set_and_legacy_timing_constructor(verdict):
    point = MutationPoint("/source/subject.py", "subject", 2, 4, "BinOp", "Add", None)
    mutant = Mutant(point, "Sub", 64)
    legacy = MutantTiming(mutant, "killed" if verdict == "timeout" else verdict, 6.03)
    assert not legacy.timed_out
    timing = MutantTiming(mutant, legacy.status, 6.03, timed_out=verdict == "timeout")
    stream = io.StringIO()
    write_mutant_event(stream, timing)
    assert stream.getvalue().endswith("\n")
    assert json.loads(stream.getvalue()) == {
        "schema_version": 2, "mutant_id": 64, "file_path": point.file_path,
        "module_name": "subject", "lineno": 2, "col_offset": 4,
        "original_op": "Add", "replacement_op": "Sub",
        "verdict": verdict,
        "wall_time_seconds": 6.03,
    }


def describe_shards_accept_old_and_new_deadlines():
    @pytest.mark.parametrize("receipt_schemas", [(1, 1), (2, 2), (1, 2), (2, 1)])
    @pytest.mark.parametrize("formats", [(1, 1), (2, 2), (1, 2), (2, 1)])
    def it_shards_accept_old_and_new_deadlines(
        tmp_path, formats, receipt_schemas,
    ):
        from pytest_leela.shard import Plan, ShardError, _result_evidence, _write_object, receipt_path, verify_results

        points = [
            MutationPoint(str(tmp_path / "subject.py"), "subject", n + 2, 4, "BinOp", "Add", None)
            for n in range(4)
        ]
        plan = Plan("seal", 2, [
            [i, "subject.py", "subject", p.lineno, 4, "Add", "Sub"]
            for i, p in enumerate(points)
        ], [[0, 2], [1, 3]], {}, "fingerprint", True)
        outputs = []
        for index, ids in enumerate(plan.members):
            path = tmp_path / f"shard-{index}.jsonl"
            with path.open("w") as stream:
                for i in ids:
                    write_mutant_event(stream, MutantTiming(
                        Mutant(points[i], "Sub", i), "killed", 0.1,
                        timed_out=True,
                    ))
            if formats[index] == 1:
                _make_historical_v1(path)
            evidence = _result_evidence(plan, index, path)
            assert evidence["outcomes"] == {"killed": 2 if formats[index] == 1 else 0,
                                            "timeout": 2 if formats[index] == 2 else 0,
                                            "survived": 0, "error": 0}
            if receipt_schemas[index] == 1:
                evidence["schema"] = 1
                evidence["outcomes"]["killed"] += evidence["outcomes"].pop("timeout")
            _write_object(receipt_path(path), evidence)
            outputs.append(path)
        expected = {"killed": 2 * formats.count(1), "timeout": 2 * formats.count(2),
                    "survived": 0, "error": 0}
        assert verify_results(plan, outputs) == expected
        assert verify_results(plan, outputs[::-1]) == expected
        # Receipt order is immaterial, but within-shard completion order is strict.
        lines = outputs[0].read_text().splitlines(keepends=True)
        outputs[0].write_text("".join(reversed(lines)))
        with pytest.raises(ShardError, match="unexpected shard JSONL identity"):
            _result_evidence(plan, 0, outputs[0])


@pytest.mark.parametrize("exception", [SystemExit, AssertionError])
@pytest.mark.parametrize("phase", ["call", "setup", "teardown"])
@pytest.mark.parametrize("prior_assertion", [False, True])
def test_deadline_report_is_not_an_observed_failure(phase, prior_assertion, exception):
    """Exercise real collector hooks, including Pytest's interrupt report."""
    from types import SimpleNamespace

    point = MutationPoint("/source/subject.py", "subject", 2, 4, "BinOp", "Add", None)
    session = InnerSession(None, None, None, ProjectModuleScope())
    collector = session.collector
    # Deliberately use the same nodeid: classification must not depend on names.
    nodeid = "test_subject.py::test_value"
    node = SimpleNamespace(nodeid=nodeid)

    def report_failure(when, exc):
        report = SimpleNamespace(
            when=when, nodeid=nodeid, passed=False, failed=True,
            longreprtext=str(exc),
        )
        # Pytest logs runtest reports before calling exception_interact.
        collector.pytest_runtest_logreport(report)
        collector.pytest_exception_interact(
            node, SimpleNamespace(excinfo=SimpleNamespace(value=exc)), report,
        )

    if prior_assertion:
        report_failure("call", AssertionError("genuine assertion"))
    session.timed_out.set()
    report_failure(phase, exception("leela: mutant timeout"))
    assert collector.failed == ([nodeid] if prior_assertion else [])
    assert collector.errors == []
    if prior_assertion:
        evidence, = collector.failure_evidence.values()
        assert "genuine assertion" in evidence.diagnostic
    else:
        assert collector.failure_evidence == {}
    result = session.result_for(Mutant(point, "Sub", 64))
    assert result.status == "killed" and result.error is None
    assert result.killing_test == (nodeid if prior_assertion else "<timeout>")
    assert result.killing_tests == [result.killing_test]
    assert result.verified_killing_test is None


def test_system_exit_report_without_deadline_remains_failure():
    """The exception's message is not a deadline marker."""
    from types import SimpleNamespace

    session = InnerSession(None, None, None, ProjectModuleScope())
    nodeid = "test_subject.py::test_value"
    report = SimpleNamespace(
        when="call", nodeid=nodeid, passed=False, failed=True,
        longreprtext="SystemExit: leela: mutant timeout",
    )
    session.collector.pytest_runtest_logreport(report)
    session.collector.pytest_exception_interact(
        SimpleNamespace(nodeid=nodeid),
        SimpleNamespace(excinfo=SimpleNamespace(value=SystemExit("leela: mutant timeout"))),
        report,
    )
    assert session.collector.failed == [nodeid]
    assert ("call", nodeid) in session.collector.failure_evidence
    point = MutationPoint("/source/subject.py", "subject", 2, 4, "BinOp", "Add", None)
    result = session.result_for(Mutant(point, "Sub", 64))
    assert result.status == "killed" and result.killing_test == nodeid
    assert result.verified_killing_test == nodeid


def test_writer_has_no_v1_fallback():
    point = MutationPoint("/source/subject.py", "subject", 2, 4, "BinOp", "Add", None)
    timing = MutantTiming(Mutant(point, "Sub", 64), "killed", 0.1, timed_out=True)
    for version in (1, 2):
        with pytest.raises(TypeError, match="format_version"):
            write_mutant_event(io.StringIO(), timing, format_version=version)


def _make_historical_v1(path):
    """Model archived v1 rows; production deliberately has no v1 writer."""
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for row in rows:
        row["schema_version"] = 1
        if row["verdict"] == "timeout":
            row["verdict"] = "killed"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def describe_shard_rejects_timeout_unless_explicit_v2():
    @pytest.mark.parametrize("version", [1, 0, 3, True, "2", None])
    def it_shard_rejects_timeout_unless_explicit_v2(tmp_path, version):
        from pytest_leela.shard import Plan, ShardError, _result_evidence

        point = MutationPoint(str(tmp_path / "subject.py"), "subject", 2, 4, "BinOp", "Add", None)
        plan = Plan("seal", 1, [[64, "subject.py", "subject", 2, 4, "Add", "Sub"]],
                    [[0]], {}, "fingerprint", True)
        path = tmp_path / "events.jsonl"
        with path.open("w") as stream:
            write_mutant_event(stream, MutantTiming(Mutant(point, "Sub", 64), "killed", 0.1,
                                                   timed_out=True))
        row = json.loads(path.read_text())
        row["schema_version"] = version
        path.write_text(json.dumps(row) + "\n")
        with pytest.raises(ShardError, match="invalid shard JSONL"):
            _result_evidence(plan, 0, path)


def describe_jsonl_cli_timeout():
    @pytest.mark.parametrize("sharded", [False, True])
    @pytest.mark.parametrize("timer_driven", [False, True])
    def it_reports_timeout_end_to_end(pytester, sharded, timer_driven):
        """Use the real CLI, engine, collector, writer and (optionally) receipts."""
        from pytest_leela.shard import verify_results

        pytester.makeini("[pytest]")
        pytester.makepyprojecttoml('[tool.pytest-leela]\noperators = ["assignment"]')
        pytester.makepyfile(
            subject="def value():\n    result = 1\n    return result\n",
            test_subject='''
                import subject
                import threading

                def describe_value():
                    def it_checks_value():
                        value = subject.value()
                        if value is None:
                            timer = threading.Timer.active
                            assert timer.interval == 5.0
                            timer.fire()
                            # Same exception as the interrupting deadline, after
                            # its event is set; real blocking is tested separately.
                            raise SystemExit("leela: mutant timeout")
                        assert value == 1
            ''',
        )
        pytester.makeconftest('''
            from types import SimpleNamespace
            from pytest_leela.runner import InnerSession

            def pytest_configure():
                if getattr(InnerSession._run_pytest, "synthetic_deadline", False):
                    return
                original = InnerSession._run_pytest

                def synthetic_deadline(self):
                    if self.finder is None:
                        return original(self)
                    self.timed_out.set()
                    self.elapsed = 0.1
                    # A failed report AFTER the signal is not an observed assertion.
                    self.collector.pytest_runtest_logreport(SimpleNamespace(
                        when="call", nodeid="test_subject.py::describe_value::it_checks_value",
                        passed=False, failed=True, longreprtext="SystemExit: deadline",
                    ))

                synthetic_deadline.synthetic_deadline = True
                InnerSession._run_pytest = synthetic_deadline
        ''')
        if timer_driven:
            # Enter real inner pytest and its collector, without waiting for a
            # deadline. Keep the blocked-thread/next-mutant watchdog test real.
            from pathlib import Path
            from tests.leela import timeout_helpers

            pytester.makeconftest(
                Path(timeout_helpers.__file__).read_text() + "\n"
                "import threading\n"
                "def pytest_configure():\n"
                "    if not hasattr(threading.Timer, 'fire'):\n"
                "        threading.Timer = ManualTimer\n"
            )
        # Match the shard CLI host fixture: pytester's subprocess helper puts
        # basetemp (and its symlinks) inside the fingerprinted project checkout.
        runtime = pytester.path.with_name(pytester.path.name + "-runtime")
        flags = ["-q", "--target=subject.py", "--basetemp", str(runtime)]

        def run(*args):
            return pytester.run(sys.executable, "-m", "pytest", *args, timeout=15)

        # The synthetic deadline patches only process-local runner state. Keep its
        # conftest identical across planning and execution, just like all sources.
        sources = {
            path: path.read_bytes()
            for path in pytester.path.iterdir()
            if path.suffix in {".py", ".ini", ".toml"}
        }
        if sharded:
            planned = run(
                *flags, "--leela-write-plan=plan.json", "--leela-shard-count=1",
            )
            assert planned.ret == 0
            assert all(path.read_bytes() == source for path, source in sources.items())
            flags += ["--leela-plan=plan.json", "--leela-shard=0/1"]
        else:
            flags += ["--leela-html=report.html"]
        result = run(*flags, "--leela-jsonl=events.jsonl")
        assert result.ret == 0
        assert all(path.read_bytes() == source for path, source in sources.items())
        assert "Overall: 0/0 killed (n/a)" in result.stdout.str()
        assert "Outcomes: 0 killed, 0 survived, 1 timeouts, 0 errors" in result.stdout.str()
        path = pytester.path / "events.jsonl"
        row, = [json.loads(line) for line in path.read_text().splitlines()]
        assert row["schema_version"] == 2
        assert row["verdict"] == "timeout"
        if sharded:
            from pytest_leela.shard import _load_plan
            plan = _load_plan(pytester.path / "plan.json")
            assert verify_results(plan, [path]) == {"killed": 0, "survived": 0, "timeout": 1, "error": 0}
        else:
            assert (pytester.path / "report.html").exists()


@pytest.mark.parametrize("version", ["1", "2", "0", "3", "timeout", "1.0"])
def test_cli_rejects_removed_jsonl_format(pytester, version):
    result = pytester.runpytest_subprocess(f"--leela-jsonl-format={version}")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert not (pytester.path / "events.jsonl").exists()


def describe_versioned_shards_keep_integrity_checks():
    @pytest.mark.parametrize("format_version", [1, 2])
    @pytest.mark.parametrize("damage", ["identity", "path", "extra", "time", "truncated", "count", "receipt"])
    def it_versioned_shards_keep_integrity_checks(tmp_path, format_version, damage):
        from pytest_leela.shard import Plan, ShardError, _result_evidence, _write_object, receipt_path, verify_results

        point = MutationPoint(str(tmp_path / "subject.py"), "subject", 2, 4, "BinOp", "Add", None)
        plan = Plan("seal", 1, [[64, "subject.py", "subject", 2, 4, "Add", "Sub"]],
                    [[0]], {}, "fingerprint", True)
        path = tmp_path / "events.jsonl"
        with path.open("w") as stream:
            write_mutant_event(stream, MutantTiming(Mutant(point, "Sub", 64), "killed", 0.1,
                                                   timed_out=True))
        if format_version == 1:
            _make_historical_v1(path)
        _write_object(receipt_path(path), _result_evidence(plan, 0, path))
        row = json.loads(path.read_text())
        if damage == "identity":
            row["original_op"] = "Mult"
        elif damage == "path":
            row["file_path"] = "subject.py"
        elif damage == "extra":
            row["unexpected"] = True
        elif damage == "time":
            row["wall_time_seconds"] = -1
        elif damage == "receipt":
            # Even a valid row with altered timing cannot reuse its prior receipt.
            row["wall_time_seconds"] += 1
        text = json.dumps(row) + "\n"
        if damage == "truncated":
            text = text[:-1]
        elif damage == "count":
            text += text
        path.write_text(text)
        with pytest.raises(ShardError):
            verify_results(plan, [path])


@pytest.mark.parametrize("outcome", ["passed", "timeout", "crash", "exit"])
def test_no_observed_call_failure_never_invents_a_killing_test(outcome):
    point = MutationPoint("/source/subject.py", "subject", 2, 4, "BinOp", "Add", None)
    session = InnerSession(None, None, None, ProjectModuleScope())
    session.collector.total = 1
    session.collector.passed.append("test_subject.py::test_value")
    session.exit_code = pytest.ExitCode.OK
    if outcome == "timeout":
        session.timed_out.set()
    elif outcome == "crash":
        session.crash = "pytest crashed"
    elif outcome == "exit":
        session.collector.deliberate_exit = "pytest exited deliberately"
    result = session.result_for(Mutant(point, "Sub", 64))
    assert result.verified_killing_test is None
    assert result.killed == (outcome == "timeout")
    assert result.killing_test == ("<timeout>" if outcome == "timeout" else None)
    assert result.killing_tests == (["<timeout>"] if outcome == "timeout" else [])
    assert result.error == {
        "passed": None, "timeout": None, "crash": "pytest crashed",
        "exit": "pytest exited deliberately",
    }[outcome]


@pytest.mark.parametrize("interruption", ["crash", "exit"])
def test_call_failure_without_deadline_does_not_override_runner_interruption(interruption):
    point = MutationPoint("/source/subject.py", "subject", 2, 4, "BinOp", "Add", None)
    session = InnerSession(None, None, None, ProjectModuleScope())
    session.collector.total = 1
    session.collector.failed.append("test_subject.py::test_value")
    if interruption == "crash":
        session.crash = "pytest crashed"
    else:
        session.collector.deliberate_exit = "pytest exited deliberately"
    result = session.result_for(Mutant(point, "Sub", 64))
    assert result.status == "error"
    assert not result.killed
    assert result.killing_test is None
    assert result.killing_tests == []
    assert result.verified_killing_test is None
    assert result.error == ("pytest crashed" if interruption == "crash" else "pytest exited deliberately")
