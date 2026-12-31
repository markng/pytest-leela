"""Cold real-runner reproductions, including the non-subsumption counterexample."""

import json
from pathlib import Path
import subprocess
import sys

import pytest



@pytest.fixture(scope="module")
def comparison(tmp_path_factory):
    root = Path(__file__).resolve().parents[2]
    output = tmp_path_factory.mktemp("coarse") / "comparison.json"
    subprocess.run(
        [sys.executable, str(root / "examples/coarse_screening/benchmark.py"),
         "--output", str(output)], check=True, capture_output=True, text=True, timeout=150,
    )
    return {(r["case"], r["mode"]): r for r in json.loads(output.read_text())}


def describe_real_coarse_runs():
    def it_observes_a_fine_kill_behind_two_surviving_coarse_peers(comparison):
        exhaustive = comparison["counterexample", "exhaustive"]
        screened = comparison["counterexample", "screen"]
        assert exhaustive["errors"] == screened["errors"] == 0
        fine_kill, = [r for r in exhaustive["outcomes"] if not r["coarse"] and r["replacement"] == "FloorDiv"]
        assert fine_kill["status"] == "killed"
        assert fine_kill["id"] in screened["deferred_ids"]
        assert not any(r["id"] == fine_kill["id"] for r in screened["outcomes"])
        assert screened["survived"] == 2
        assert screened["deferred"] == 2
        assert not screened["complete"]

    def it_runs_every_fine_when_strong_tests_kill_all_coarse_peers(comparison):
        exhaustive = comparison["well_covered", "exhaustive"]
        screened = comparison["well_covered", "screen"]
        assert screened["complete"]
        assert screened["deferred"] == screened["survived"] == screened["errors"] == 0
        assert exhaustive["outcomes"] == screened["outcomes"]
        assert screened["coarse_executed"] == 3
        assert screened["fine_executed"] == 7
        assert comparison["well_covered", "off"]["coarse_executed"] == 0

    def it_preserves_the_survivor_and_saves_executions_without_claiming_equal_outcomes(comparison):
        exhaustive = comparison["poorly_covered", "exhaustive"]
        screened = comparison["poorly_covered", "screen"]
        assert screened["survived"] == 1
        assert screened["deferred"] == 5
        assert exhaustive["fine_executed"] - screened["fine_executed"] == 5
        assert exhaustive["coarse_executed"] == screened["coarse_executed"] == 3
        assert screened["errors"] == exhaustive["errors"] == 0

    def it_exposes_cli_screening_and_fails_visibly_for_incomplete_results(pytester):
        pytester.makepyfile(subject="def f():\n    x = 1 * 0\n    return 42\n")
        pytester.makepyfile(describe_subject="from subject import f\ndef describe_f():\n    def it_checks():\n        assert f() == 42\n")
        pytester.makeini("[pytest]\npython_files = describe_*.py\n")
        result = pytester.runpytest_subprocess("--leela", "--leela-coarse=screen", "--target=subject.py", "-q")
        assert result.ret == 1
        result.stdout.fnmatch_lines(["*INCOMPLETE: 2 deferred/untested fine mutants*"])
        result.assert_outcomes(passed=1)

    def it_rechecks_changed_test_dependencies_before_resuming_fines(pytester):
        pytester.makepyfile(subject="def f():\n    x = 1 + 2\n    return x\n")
        dependency = pytester.makepyfile(
            checks="def check(value):\n    assert value in (None, 3)\n",
        )
        pytester.makepyfile(describe_subject=(
            "from subject import f\nfrom checks import check\n"
            "def describe_f():\n    def it_checks():\n        check(f())\n"
        ))
        pytester.makeini("[pytest]\npython_files = describe_*.py\n")
        options = ("--leela", "--leela-coarse=screen", "--target=subject.py", "-q")
        weak = pytester.runpytest_subprocess(*options, "--leela-jsonl=weak.jsonl")
        assert weak.ret == 1
        weak.assert_outcomes(passed=1)
        assert "INCOMPLETE" in weak.stdout.str()
        weak_events = [json.loads(line) for line in (pytester.path / "weak.jsonl").read_text().splitlines()]
        assert any(e["replacement_op"] == "rhs_to_none" and e["verdict"] == "survived" for e in weak_events)
        assert not any(e["original_op"] == "Add" for e in weak_events)

        # Keep the original assertion and test selection intact. Only a test's
        # dependency changes; a previous survivor must not persist as a verdict.
        dependency.write_text(dependency.read_text() + "\n    assert value is not None\n")
        strong = pytester.runpytest_subprocess(*options, "--leela-jsonl=strong.jsonl")
        assert strong.ret == 0
        strong.assert_outcomes(passed=1)
        assert "INCOMPLETE" not in strong.stdout.str()
        strong_events = [json.loads(line) for line in (pytester.path / "strong.jsonl").read_text().splitlines()]
        assert all(e["verdict"] == "killed" for e in strong_events)
        assert any(e["replacement_op"] == "rhs_to_none" for e in strong_events)
        assert any(e["original_op"] == "Add" for e in strong_events)
        assert len(strong_events) > len(weak_events)

    def it_rejects_cli_sharding_with_coarse_probes(pytester):
        from pytest_leela.plugin import _shard_options

        config = pytester.parseconfig("--leela-write-plan=plan.json", "--leela-shard-count=2", "--leela-coarse=screen")
        with pytest.raises(pytest.UsageError, match="unsharded"):
            _shard_options(config)
