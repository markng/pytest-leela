"""Reporting-only regressions using result objects, not an external target run."""

import io
import json

from pytest_leela.html_report import _build_html_viewer, _build_report_data
from pytest_leela.models import Mutant, MutantResult, MutantTiming, MutationPoint, RunResult
from pytest_leela.mutant_events import write_mutant_event
from pytest_leela.output import format_json_report, format_terminal_report


def _result(index, *, killed=False, killing_test=None, error=None):
    point = MutationPoint("/source/subject.py", "subject", index, 4, "BinOp", "Add", None)
    return MutantResult(
        Mutant(point, "Sub", index), killed, 1, killing_test, 0.1,
        killing_tests=[killing_test] if killing_test else [], error=error,
    )


def test_reports_separate_kills_survivors_timeouts_and_errors():
    for with_error in (False, True):
        kill = _result(1, killed=True, killing_test="test_subject.py::test_value")
        kill.verified_killing_test = kill.killing_test
        survivor = _result(2)
        timeout = _result(3, killed=True, killing_test="<timeout>")
        results = [kill, survivor, timeout]
        if with_error:
            results.append(_result(4, error="no tests ran"))
        run = RunResult(["/source/subject.py"], len(results), len(results), 0, results, 0.3)

        terminal = format_terminal_report(run)
        assert "Overall: 1/2 killed (50.0%)" in terminal
        assert f"Outcomes: 1 killed, 1 survived, 1 timeouts, {int(with_error)} errors" in terminal
        file_line = next(line for line in terminal.splitlines() if "subject.py" in line)
        assert "1/2 killed (50.0%)" in file_line
        assert "1 survived, 1 timeouts" in file_line
        assert terminal.count("SURVIVED") == 1
        assert terminal.count("TIMEOUT") == 1
        assert terminal.count("ERROR") == int(with_error)

        html_data = _build_report_data(run)
        for summary in (json.loads(format_json_report(run)), html_data["summary"]):
            assert summary["killed"] == 1
            assert summary["survived"] == 1
            assert summary["timeouts"] == 1
            assert summary["errors"] == int(with_error)
            assert summary["mutation_score"] == 50.0
        file_data = html_data["files"]["subject.py"]
        assert file_data["stats"]["killed"] == 1
        assert file_data["stats"]["timeouts"] == 1
        assert file_data["stats"]["errors"] == int(with_error)
        timeout_data = file_data["mutants"][2]
        assert timeout_data["status"] == "timeout"
        assert not timeout_data["killed"]
        assert timeout_data["killing_test"] is None
        assert timeout_data["killing_tests"] == []
        viewer = _build_html_viewer(json.dumps(html_data))
        assert 'status-error">Timeout</span>' in viewer
        assert 'summary.timeouts + " timeouts"' in viewer

        # Historical API/admission semantics are NOT the display score.
        assert run.killed == 2
        assert run.mutants_scored == 3
        assert run.mutation_score == 2 / 3 * 100
        assert run.survived == [survivor]
        assert timeout.status == "killed"
        assert timeout.verified_killing_test is None


def test_default_v1_timeout_event_bytes_are_unchanged():
    timeout = _result(3, killed=True, killing_test="<timeout>")
    stream = io.StringIO()
    write_mutant_event(stream, MutantTiming(timeout.mutant, timeout.status, 0.1, timed_out=True))
    assert stream.getvalue() == (
        '{"schema_version": 1, "mutant_id": 3, "file_path": "/source/subject.py", '
        '"module_name": "subject", "lineno": 3, "col_offset": 4, "original_op": "Add", '
        '"replacement_op": "Sub", "verdict": "killed", "wall_time_seconds": 0.1}\n'
    )


def test_confirmed_failure_does_not_need_a_verified_hint_to_be_a_display_kill():
    # Confirmed setup/import failures need not have a verified call-phase hint.
    failure = _result(1, killed=True, killing_test="<import of subject>")
    assert failure.verified_killing_test is None
    assert failure.reporting_status == "killed"


def test_timeout_only_has_no_display_kills_or_survivors():
    timeout = _result(1, killed=True, killing_test="<timeout>")
    run = RunResult(["/source/subject.py"], 1, 1, 0, [timeout], 0.1)
    terminal = format_terminal_report(run)
    assert "Overall: 0/0 killed (n/a)" in terminal
    assert "Outcomes: 0 killed, 0 survived, 1 timeouts, 0 errors" in terminal
    for summary in (json.loads(format_json_report(run)), _build_report_data(run)["summary"]):
        assert summary["killed"] == summary["survived"] == summary["errors"] == 0
        assert summary["timeouts"] == 1
        assert summary["mutation_score"] == 0
    assert run.killed == 1 and run.mutation_score == 100
