"""Exercise the optional coverage resource against an actual clean pytest run."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from pytest_leela.mcp import URI as MUTATION_URI
from pytest_leela.mcp_coverage import CoverageStatus, URI

SUBJECT = 'def outcome(value):\n    if value:\n        return "yes"\n    return "no"\n'
CHECK = ('from subject import outcome\n\n'
         'def describe_outcome():\n'
         '    def it_returns_yes_for_true():\n'
         '        assert outcome(True) == "yes"\n')


@pytest.fixture
def clean_project(tmp_path):
    (tmp_path / "subject.py").write_text(SUBJECT)
    (tmp_path / "describe_subject.py").write_text(CHECK)
    (tmp_path / "pytest.ini").write_text("[pytest]\npython_files=describe_*.py\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=test@example.test",
                    "-c", "user.name=Coverage example", "commit", "-q",
                    "--allow-empty", "-m", "Start clean coverage fixture"], check=True)
    return tmp_path


def capture(root: Path, *, branch: bool = True) -> Path:
    artifact = root / "coverage-snapshot.json"
    result = subprocess.run([
        sys.executable, "-m", "pytest_leela.mcp_coverage", "--checkout", str(root),
        "--source", "subject.py", "--watch", "describe_subject.py",
        "--watch", "pytest.ini", "--output", str(artifact), "--", "-q",
        "-p", "pytest_describe.plugin", "-p", "pytest_cov.plugin",
        "--cov=subject", "--cov-report=json:{coverage_json}", "describe_subject.py",
        *(["--cov-branch"] if branch else []),
    ], cwd=root, env=dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"),
        capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "1 passed" in result.stdout
    return artifact


def describe_line_and_branch_coverage():
    @pytest.mark.parametrize("branch", [True, False])
    def it_reports_real_gaps_without_inventing_unmeasured_arcs(clean_project, branch):
        artifact = capture(clean_project, branch=branch)
        coverage = CoverageStatus(clean_project, artifact)
        snapshot = coverage.snapshot()
        assert snapshot["state"] == "ready"
        assert snapshot["branch_coverage"] is branch
        assert snapshot["files"] == {
            "subject.py": {"missing_lines": [4],
                           "missing_branches": [[2, 4]] if branch else None},
        }
        assert snapshot["unmeasured_files"] == []

    def it_discards_a_snapshot_when_tests_or_active_revision_change(clean_project):
        coverage = CoverageStatus(clean_project, capture(clean_project))
        assert coverage.snapshot("1" * 40)["state"] == "stale"
        (clean_project / "describe_subject.py").write_text(CHECK + "# edit\n")
        snapshot = coverage.snapshot()
        assert snapshot["state"] == "stale"
        assert snapshot["files"] == {}
        assert snapshot["branch_coverage"] is None

    def it_distinguishes_a_missing_or_malformed_artifact_from_full_coverage(clean_project):
        missing = clean_project / "coverage-snapshot.json"
        coverage = CoverageStatus(clean_project, missing)
        assert coverage.snapshot()["state"] == "unavailable"
        missing.write_text('{"schema_version": 1}')
        assert coverage.snapshot()["state"] == "unavailable"


def describe_coverage_stdio():
    def it_notifies_coverage_subscribers_without_changing_the_mutation_resource(clean_project):
        artifact = capture(clean_project)

        async def run():
            params = StdioServerParameters(command=sys.executable, args=[
                "-m", "pytest_leela.mcp", "--checkout", str(clean_project),
                "--status", str(clean_project / "watch.jsonl"),
                "--events-dir", str(clean_project), "--coverage-snapshot", str(artifact),
            ])
            notices = []
            changed = asyncio.Event()

            async def handler(message):
                root = getattr(message, "root", None)
                if getattr(root, "method", None) == "notifications/resources/updated":
                    notices.append(str(root.params.uri))
                    changed.set()

            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer, message_handler=handler) as client:
                    await client.initialize()
                    assert {str(r.uri) for r in (await client.list_resources()).resources} == {
                        URI, MUTATION_URI,
                    }

                    async def snapshot(uri):
                        return json.loads((await client.read_resource(uri)).contents[0].text)

                    mutation_before = await snapshot(MUTATION_URI)
                    await client.subscribe_resource(MUTATION_URI)
                    await client.subscribe_resource(URI)
                    assert (await snapshot(URI))["files"]["subject.py"]["missing_branches"] == [[2, 4]]
                    (clean_project / "subject.py").write_text(SUBJECT + "# edit\n")
                    async with asyncio.timeout(5):
                        await changed.wait()
                    assert notices == [URI]
                    assert (await snapshot(URI))["state"] == "stale"
                    assert await snapshot(MUTATION_URI) == mutation_before
                    await client.unsubscribe_resource(URI)
                    await client.unsubscribe_resource(MUTATION_URI)

        asyncio.run(run())
