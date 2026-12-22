"""Production reader contract; reuses the independent 5f85675 fixture bundle."""
import asyncio
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import mcp.types as types

from examples.leela_synthetic.fixture import prepare
from tests.leela.describe_synthetic_mcp import record
from pytest_leela.mcp_status import Status

URI = "leela://mutation/status"


@pytest.fixture
def seam(tmp_path):
    prepare(tmp_path / "checkout")
    checkout = tmp_path / "checkout"
    events = checkout / ".git" / "leela-watch"
    events.mkdir(mode=0o700)
    journal = events / "status.jsonl"
    run = "a" * 32
    revision = subprocess.check_output(["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip()
    status = {"watch": "running", "run_id": run, "revision": revision,
              "scope": "full", "selection_reason": "full-target-fallback"}
    journal.write_text(json.dumps(status) + "\n")
    with (events / "lock").open("wb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield Status(checkout, journal, events, .1), status, events / f"{run}.jsonl"


def describe_status_seam():
    @pytest.mark.parametrize("verdict,evidence,signal", [
        ("survived", False, "survived"), ("killed", True, "slow_kill"),
        ("killed", False, "killed"), ("error", True, "error"),
        ("timeout", True, "timeout"),
    ])
    def it_requires_explicit_assertion_evidence_for_slow_kills(seam, verdict, evidence, signal):
        reader, _, path = seam
        row = record(verdict) | {"file_path": str(reader.checkout / "subject.py")}
        if evidence:
            row["assertion_backed"] = True
        path.write_text(json.dumps(row) + "\n")
        snapshot = reader.snapshot()
        assert snapshot["events"][0]["signal"] == signal
        assert snapshot["events"][0]["verdict"] == verdict
        assert not snapshot["completion_verified"]

    def it_handles_partial_duplicate_replaced_and_conflicting_rows(seam):
        reader, _, path = seam
        row = record() | {"file_path": str(reader.checkout / "subject.py")}
        line = json.dumps(row) + "\n"
        path.write_text(line + line + '{"schema_version":')
        assert len(reader.snapshot()["events"]) == 1
        path.write_text(line + json.dumps(row | {"verdict": "error"}) + "\n")
        assert reader.snapshot()["state"] == "unknown"
        assert reader.snapshot()["events"] == []
        path.write_text("")
        assert reader.snapshot()["events"] == []

    @pytest.mark.parametrize("watch,code", [("superseded", None), ("unknown", None),
                                            ("process-exited", 2)])
    def it_invalidates_stale_or_failed_generations(seam, watch, code):
        reader, status, path = seam
        path.write_text(json.dumps(record() | {"file_path": str(reader.checkout / "subject.py")}) + "\n")
        reader.journal.write_text(json.dumps(status | {"watch": watch, "exit_code": code}) + "\n")
        assert reader.snapshot()["events"] == []

    def it_does_not_revive_a_dead_watcher_journal(seam):
        reader, _, path = seam
        path.write_text(json.dumps(record() | {"file_path": str(reader.checkout / "subject.py")}) + "\n")
        # Removing lock is not permission to read old events.
        (reader.events / "lock").unlink()
        assert reader.snapshot()["state"] == "unknown"
        assert reader.snapshot()["events"] == []


def describe_production_stdio():
    def it_matches_standalone_cli_to_real_early_feedback_and_reconnects_without_execution(seam):
        reader, status, path = seam
        notices = []

        async def handler(message):
            if isinstance(message, types.ServerNotification):
                if isinstance(message.root, types.ResourceUpdatedNotification):
                    notices.append(str(message.root.params.uri))

        async def check():
            params = StdioServerParameters(command=sys.executable, args=[
                "-m", "pytest_leela.mcp", "--checkout", str(reader.checkout),
                "--status", str(reader.journal), "--events-dir", str(reader.events),
                "--soft-time-threshold", ".1"], cwd=str(reader.checkout))
            async with stdio_client(params) as (r, w):
                async with ClientSession(r, w, message_handler=handler) as client:
                    init = await client.initialize()
                    assert init.capabilities.resources.subscribe
                    assert init.capabilities.tools is None
                    assert init.capabilities.prompts is None
                    assert [str(r.uri) for r in (await client.list_resources()).resources] == [URI]
                    with pytest.raises(Exception):
                        await client.read_resource("leela://mutation/../../etc/passwd")
                    await client.subscribe_resource(URI)

                    async def snapshot():
                        result = await client.read_resource(URI)
                        assert result.contents[0].mimeType == "application/json"
                        return json.loads(result.contents[0].text)

                    assert (await snapshot())["events"] == []
                    assert not path.exists()  # Read/subscribe did not start pytest.
                    with (reader.checkout / "producer.log").open("wb") as log:
                        process = subprocess.Popen([
                            sys.executable, "-m", "pytest", "-p", "leela", "-q",
                            "--target", "subject.py", "--leela-jsonl", str(path)],
                            cwd=reader.checkout, stdout=log, stderr=log,
                            env={"PATH": os.defpath, "LANG": "C.UTF-8",
                                 "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                                 "PYTEST_PLUGINS": "pytest_describe.plugin"})
                        try:
                            async with asyncio.timeout(25):
                                while True:
                                    early = await snapshot()
                                    if len(early["events"]) == 2 and (reader.checkout / "blocked").exists():
                                        break
                                    await asyncio.sleep(.02)
                            assert process.poll() is None
                            cli = subprocess.run(
                                [sys.executable, *params.args, "--once"],
                                cwd=reader.checkout, capture_output=True, text=True,
                                timeout=10, check=True,
                            )
                            assert not cli.stderr
                            assert json.loads(cli.stdout) == early
                            assert not (reader.checkout / "release").exists()
                            assert [e["signal"] for e in early["events"]] == ["survived", "slow_kill"]
                            assert [e["verdict"] for e in early["events"]] == ["survived", "killed"]
                            assert early["events"][1]["assertion_backed"] is True
                            assert early["events"][1]["wall_time_seconds"] >= .3
                            assert (reader.checkout / "slow-behavior-failed").exists()
                            assert all(e["identity"] == early["identity"] for e in early["events"])
                            await asyncio.sleep(.1)
                            count = len(notices)
                            assert count >= 1 and set(notices) == {URI}
                            await client.unsubscribe_resource(URI)
                            await client.subscribe_resource(URI)
                            await asyncio.sleep(.1)
                            assert len(notices) == count
                            assert await snapshot() == early
                        finally:
                            (reader.checkout / "release").touch()
                            process.wait(timeout=15)
                        assert process.returncode == 1, (reader.checkout / "producer.log").read_text()
                    async with asyncio.timeout(5):
                        while len((await snapshot())["events"]) != 3:
                            await asyncio.sleep(.02)
                    reader.journal.write_text(json.dumps(status | {"watch": "superseded"}) + "\n")
                    assert (await snapshot())["events"] == []
                    await client.unsubscribe_resource(URI)
                    await asyncio.sleep(.1)
            # Reconnection sees only the latest generation, with stable ids.
            reader.journal.write_text(json.dumps(status) + "\n")
            async with stdio_client(params) as (r, w):
                async with ClientSession(r, w) as client:
                    await client.initialize()
                    fresh = json.loads((await client.read_resource(URI)).contents[0].text)
                    assert len(fresh["events"]) == 3
                    assert fresh["identity"] == early["identity"]
                    assert fresh["events"][:2] == early["events"]
        asyncio.run(check())


def describe_assertion_evidence_writer():
    @pytest.mark.parametrize("phase,exception,expected", [
        ("call", "AssertionError", True), ("call", "RuntimeError", False),
        ("setup", "AssertionError", False),
    ])
    def it_never_labels_confirmed_setup_or_nonassertion_kills_as_assertions(pytester, phase, exception, expected):
        from examples.leela_synthetic.fixture import SOURCE
        pytester.makepyfile(subject=SOURCE)
        pytester.makepyprojecttoml('[tool.pytest-leela]\noperators=["assignment"]\n')
        body = ("import pytest\nimport subject\n\n"
                "@pytest.fixture\ndef value():\n"
                + (f"    if subject.first() is None:\n        raise {exception}('mutated')\n"
                   if phase == "setup" else "    pass\n")
                + "\ndef describe_subject():\n    def it_checks(value):\n"
                + (f"        if subject.first() is None:\n            raise {exception}('mutated')\n"
                   if phase == "call" else "        subject.first()\n"))
        pytester.makepyfile(test_subject=body)
        result = pytester.runpytest_subprocess("--leela-jsonl", "events.jsonl", "--target", "subject.py", "-q")
        assert result.ret == 1  # Other two unexercised mutants survive.
        first = json.loads((pytester.path / "events.jsonl").read_text().splitlines()[0])
        assert first["verdict"] == "killed"
        assert first.get("assertion_backed", False) is expected


def describe_mcp_validation_and_identity():
    @pytest.mark.parametrize("changes", [
        {"schema_version": 1}, {"schema_version": True}, {"mutant_id": True},
        {"mutant_id": -1}, {"wall_time_seconds": float("nan")},
        {"wall_time_seconds": float("inf")}, {"wall_time_seconds": -1},
        {"verdict": "slow_kill"}, {"lineno": 0}, {"col_offset": -1},
        {"assertion_backed": 1}, {"file_path": "/outside/subject.py"},
    ])
    def it_fails_closed_on_malformed_v2_rows(seam, changes):
        reader, _, path = seam
        row = record() | {"file_path": str(reader.checkout / "subject.py")} | changes
        path.write_text(json.dumps(row) + "\n")
        result = reader.snapshot()
        assert result["state"] == "unknown"
        assert result["events"] == []

    @pytest.mark.parametrize("threshold", [0, -1, float("nan"), float("inf")])
    def it_rejects_invalid_soft_thresholds(seam, threshold):
        reader, _, _ = seam
        with pytest.raises(ValueError, match="finite and positive"):
            Status(reader.checkout, reader.journal, reader.events, threshold)

    def it_switches_generations_without_replaying_old_mutant_ids(seam):
        reader, status, path = seam
        path.write_text(json.dumps(record() | {"file_path": str(reader.checkout / "subject.py")}) + "\n")
        old = reader.snapshot()
        new = status | {"run_id": "b" * 32, "revision": "c" * 40}
        reader.journal.write_text(json.dumps(status) + "\n" + json.dumps(new) + "\n")
        fresh = reader.snapshot()
        assert fresh["identity"] != old["identity"]
        assert fresh["events"] == []
        reader.journal.write_text("")
        assert reader.snapshot()["identity"] is None

    def it_keeps_verified_rows_but_never_certifies_an_exited_batch(seam):
        reader, status, path = seam
        path.write_text(json.dumps(record("survived") | {"file_path": str(reader.checkout / "subject.py")}) + "\n")
        reader.journal.write_text(json.dumps(status | {"watch": "process-exited", "exit_code": 1,
                                                       "events": str(path)}) + "\n")
        snapshot = reader.snapshot()
        assert snapshot["state"] == "process-exited" and snapshot["exit_code"] == 1
        assert snapshot["events"][0]["signal"] == "survived"
        assert not snapshot["completion_verified"]


def describe_cli_fallback():
    def it_reads_status_without_importing_the_optional_sdk(seam, monkeypatch, capsys):
        import builtins
        from pytest_leela.mcp import main

        reader, _, _ = seam
        original = builtins.__import__

        def without_sdk(name, *args, **kwargs):
            if name == "mcp" or name.startswith("mcp."):
                raise AssertionError("CLI fallback imported optional SDK")
            return original(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", without_sdk)
        main(["--checkout", str(reader.checkout), "--status", str(reader.journal),
              "--events-dir", str(reader.events), "--soft-time-threshold", ".1", "--once"])
        result = json.loads(capsys.readouterr().out)
        assert result == reader.snapshot()


def describe_mcp_import():
    def it_is_inert_when_imported_with_unrelated_cli_arguments(monkeypatch, capsys):
        # Import in a test body, never during collection: an entry-guard mutant
        # must fail an ordinary test rather than abort the inner pytest session.
        import importlib

        monkeypatch.setattr(sys, "argv", ["pytest", "--not-an-mcp-option"])
        from pytest_leela import mcp
        # Exercise the guard even if the CLI fallback test imported it first.
        importlib.reload(mcp)
        assert mcp.URI == URI
        assert capsys.readouterr() == ("", "")


def describe_status_validation_boundaries():
    @pytest.mark.parametrize("seconds,signal", [(0, "killed"), (.099, "killed"), (.1, "slow_kill")])
    def it_applies_the_inclusive_soft_threshold(seam, seconds, signal):
        reader, _, path = seam
        row = record(seconds=seconds) | {
            "file_path": str(reader.checkout / "subject.py"), "assertion_backed": True}
        path.write_text(json.dumps(row) + "\n")
        assert reader.snapshot()["events"][0]["signal"] == signal

    @pytest.mark.parametrize("changes", [
        {"lineno": True}, {"col_offset": True}, {"wall_time_seconds": True},
        {"wall_time_seconds": "1"}, {"file_path": "subject.py"},
        {"file_path": "/tmp/../subject.py"}, {"module_name": None},
        {"original_op": 1}, {"replacement_op": []},
    ])
    def it_rejects_bad_types_and_noncanonical_paths(seam, changes):
        reader, _, _ = seam
        row = record() | {"file_path": str(reader.checkout / "subject.py")} | changes
        with pytest.raises(ValueError):
            reader.validate(row)

    @pytest.mark.parametrize("field,value", [
        ("run_id", "a" * 31), ("run_id", "A" * 32), ("run_id", 42),
        ("revision", "c" * 39), ("revision", "c" * 65), ("revision", None),
    ])
    def it_rejects_invalid_generation_identity(seam, field, value):
        reader, status, _ = seam
        reader.journal.write_text(json.dumps(status | {field: value}) + "\n")
        snapshot = reader.snapshot()
        assert snapshot["state"] == "unknown"
        assert snapshot["identity"] is None
        assert snapshot["events"] == []

    def it_invalidates_rows_if_the_generation_changes_during_read(seam, monkeypatch):
        from pytest_leela import mcp_status
        reader, status, path = seam
        path.write_text(json.dumps(record() | {"file_path": str(reader.checkout / "subject.py")}) + "\n")
        original = mcp_status.rows
        calls = 0

        def racing_rows(source):
            nonlocal calls
            if source == reader.journal:
                calls += 1
                if calls == 2:
                    return [status | {"revision": "f" * 40}]
            return original(source)

        monkeypatch.setattr(mcp_status, "rows", racing_rows)
        result = reader.snapshot()
        assert calls == 2
        assert result["state"] == "unknown"
        assert result["events"] == []

    @pytest.mark.parametrize("failure", [OSError, ValueError, TypeError])
    def it_never_exposes_exception_payloads_in_resource_diagnostics(seam, monkeypatch, failure):
        reader, _, _ = seam

        def broken(result):
            raise failure("PRIVATE user source and /secret/path")

        monkeypatch.setattr(reader, "_read", broken)
        snapshot = reader.snapshot()
        assert snapshot["state"] == "unknown"
        assert snapshot["events"] == []
        assert snapshot["diagnostic"] == "status input unavailable or invalid"
        assert "PRIVATE" not in json.dumps(snapshot)


def describe_cli_private_errors():
    @pytest.mark.parametrize("failure,message", [
        (OSError, "status input unavailable or invalid"),
        (ValueError, "status input unavailable or invalid"),
        (ImportError, "install pytest-leela[mcp] for stdio MCP"),
    ])
    def it_reports_safe_errors_only_on_stderr(monkeypatch, capsys, failure, message):
        from pytest_leela import mcp

        def broken(*args):
            raise failure("PRIVATE user source and /secret/path")

        monkeypatch.setattr(mcp, "Status", broken)
        with pytest.raises(SystemExit) as caught:
            mcp.main(["--checkout", ".", "--status", "status", "--events-dir", ".", "--once"])
        assert caught.value.code == 2
        output = capsys.readouterr()
        assert output.out == ""
        assert message in output.err
        assert "PRIVATE" not in output.err
        assert "/secret/path" not in output.err


def describe_status_missing_and_exited_inputs():
    def it_returns_an_empty_record_list_for_a_missing_journal(tmp_path):
        from pytest_leela.mcp_status import rows

        missing = tmp_path / "absent.jsonl"
        assert rows(missing) == []
        assert not missing.exists()

    @pytest.mark.parametrize("watch", ["superseded", "unknown", "private-invalid-state"])
    def it_preserves_known_invalidation_states_without_exposing_other_states(seam, watch):
        reader, status, _ = seam
        reader.journal.write_text(json.dumps(status | {"watch": watch}) + "\n")
        snapshot = reader.snapshot()
        assert snapshot["state"] == (watch if watch == "superseded" else "unknown")
        assert snapshot["identity"] is None
        assert snapshot["events"] == []
        assert not snapshot["completion_verified"]
        assert "private-invalid-state" not in json.dumps(snapshot)

    @pytest.mark.parametrize("code,valid", [(0, True), (1, True), (2, False),
                                             (True, False), (False, False), (0.0, False)])
    def it_requires_both_integer_type_and_allowed_value_for_exit_status(seam, code, valid):
        reader, status, path = seam
        row = record() | {"file_path": str(reader.checkout / "subject.py")}
        path.write_text(json.dumps(row) + "\n")
        reader.journal.write_text(json.dumps(status | {
            "watch": "process-exited", "exit_code": code, "events": str(path),
        }) + "\n")
        snapshot = reader.snapshot()
        assert snapshot["state"] == ("process-exited" if valid else "unknown")
        assert len(snapshot["events"]) == int(valid)
        assert snapshot["identity"]["run"] == status["run_id"]
        assert not snapshot["completion_verified"]
