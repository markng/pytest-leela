"""Fast controls for assertion evidence, independent of real-time deadlines."""

import json

import pytest

from pytest_leela.models import Mutant, MutationPoint
from pytest_leela.runner import InnerSession, ProjectModuleScope


def describe_runner_assertion_evidence():
    @pytest.mark.parametrize("assertion,timed_out,exit_code,backed", [
        (True, False, pytest.ExitCode.TESTS_FAILED, True),
        (False, False, pytest.ExitCode.TESTS_FAILED, False),
        (True, True, pytest.ExitCode.TESTS_FAILED, False),
        (True, False, pytest.ExitCode.INTERNAL_ERROR, False),
    ])
    def it_requires_a_fresh_assertion_without_timeout_or_runner_error(
        tmp_path, assertion, timed_out, exit_code, backed,
    ):
        session = InnerSession(None, None, None, ProjectModuleScope())
        session.collector.failed.append("describe_subject.py::it_fails")
        session.collector.total = 1
        session.collector.session_started = True
        if assertion:
            session.collector.assertion_failures.add(session.collector.failed[0])
        if timed_out:
            session.timed_out.set()
        session.exit_code = exit_code
        # No run or clock is needed: classify an immutable completed attempt.
        session.elapsed = 0.125
        point = MutationPoint(str(tmp_path / "subject.py"), "subject", 2, 4,
                              "BinOp", "Add", None)
        result = session.result_for(Mutant(point, "Sub", 0))
        assert result.killed is True
        assert result.error is None
        assert result.killing_test == session.collector.failed[0]
        assert result.assertion_backed is backed
        assert result.verified_killing_test == (
            session.collector.failed[0]
            if not timed_out and exit_code == pytest.ExitCode.TESTS_FAILED else None
        )
        assert result.time_seconds == 0.125
        assert result.test_ids_run == session.collector.failed


def describe_shard_assertion_evidence():
    @pytest.mark.parametrize("schema,verdict,evidence,valid", [
        (2, "killed", True, True),
        (2, "killed", False, False),
        (2, "killed", 1, False),
        (1, "killed", True, False),
        (2, "survived", True, False),
        (2, "timeout", True, False),
        (2, "error", True, False),
        (1, "killed", None, True),
        (2, "survived", None, True),
    ])
    def it_accepts_evidence_only_for_v2_assertion_kills(
        tmp_path, schema, verdict, evidence, valid,
    ):
        from pytest_leela.shard import Plan, ShardError, _result_evidence

        plan = Plan("seal", 1, [[0, "subject.py", "subject", 2, 4, "Add", "Sub"]],
                    [[0]], {}, "fingerprint", False)
        path = tmp_path / "events.jsonl"
        row = dict(schema_version=schema, mutant_id=0,
                   file_path=str(tmp_path / "subject.py"), module_name="subject",
                   lineno=2, col_offset=4, original_op="Add", replacement_op="Sub",
                   verdict=verdict, wall_time_seconds=0.125)
        if evidence is not None:
            row["assertion_backed"] = evidence
        raw = (json.dumps(row) + "\n").encode()
        path.write_bytes(raw)
        if valid:
            result = _result_evidence(plan, 0, path)
            assert result["completed"] == 1
            assert result["outcomes"] == {
                outcome: int(outcome == verdict)
                for outcome in ("killed", "survived", "timeout", "error")
            }
        else:
            with pytest.raises(ShardError, match="invalid shard JSONL v1/v2 row"):
                _result_evidence(plan, 0, path)
        assert path.read_bytes() == raw
