"""Non-overlapping synthetic-producer experiment, using pytest-describe."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import sys

import pytest

from examples.leela_synthetic.fixture import prepare
from examples.leela_synthetic.projection import Projection, RunIdentity

ROOT = Path(__file__).resolve().parents[2]
URI = "leela://synthetic/live"


def record(verdict="killed", seconds=1.0):
    return dict(schema_version=2, mutant_id=0, file_path="/fixture/subject.py",
                module_name="subject", lineno=2, col_offset=12,
                original_op="assignment", replacement_op="rhs_to_none",
                verdict=verdict, wall_time_seconds=seconds)


def describe_projection():
    @pytest.mark.parametrize("verdict,seconds,signal", [
        ("survived", 1, "survived"), ("killed", .3, "slow_kill"),
        ("killed", .01, "killed"), ("timeout", 5, "timeout"),
        ("error", 5, "error"),
    ])
    def it_never_infers_a_slow_kill_from_other_verdicts(verdict, seconds, signal):
        identity = RunIdentity("/fixture", "abc", "run")
        projection = Projection(identity, .1)
        projection.start()
        assert projection.accept(record(verdict, seconds), identity)
        assert projection.events[0].signal == signal
        assert projection.events[0].verdict == verdict
        assert "killing_test" not in projection.snapshot()

    def it_deduplicates_and_rejects_an_obsolete_generation():
        identity = RunIdentity("/fixture", "abc", "run")
        projection = Projection(identity, .1)
        projection.start()
        for field in ("checkout", "revision", "run"):
            assert not projection.accept(record(), replace(identity, **{field: "old"}))
        assert projection.accept(record(), identity)
        assert not projection.accept(record(), identity)
        assert len(projection.events) == 1

    @pytest.mark.parametrize("changes", [
        {"schema_version": 1}, {"wall_time_seconds": float("nan")},
        {"wall_time_seconds": -1}, {"file_path": "/fixture/../secret"},
        {"verdict": "slow_kill"}, {"mutant_id": True},
    ])
    def it_rejects_invalid_records(changes):
        identity = RunIdentity("/fixture", "abc", "run")
        with pytest.raises(ValueError):
            projection = Projection(identity, .1)
            projection.start()
            projection.accept(record() | changes, identity)


def describe_live_stdio_probe():
    def it_delivers_both_real_results_before_completion_without_replay(tmp_path):
        pytest.importorskip("mcp")
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        import mcp.types as types

        checkout = tmp_path / "synthetic"
        prepare(checkout)
        notices = []
        seen = set()

        async def handler(message):
            if isinstance(message, types.ServerNotification):
                if isinstance(message.root, types.ResourceUpdatedNotification):
                    notices.append(str(message.root.params.uri))

        async def check():
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "examples.leela_synthetic.probe", "serve", str(checkout)],
                cwd=str(ROOT),
            )
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer, message_handler=handler) as client:
                    initialized = await client.initialize()
                    assert initialized.capabilities.resources.subscribe
                    resources = await client.list_resources()
                    assert [str(r.uri) for r in resources.resources] == [URI]
                    with pytest.raises(Exception):
                        await client.read_resource("leela://synthetic/../../etc/passwd")
                    assert initialized.capabilities.tools is None
                    assert initialized.capabilities.prompts is None
                    await client.subscribe_resource(URI)

                    async def snapshot():
                        result = await client.read_resource(URI)
                        assert result.contents[0].mimeType == "application/json"
                        return json.loads(result.contents[0].text)

                    async with asyncio.timeout(25):
                        while True:
                            early = await snapshot()
                            if len(early["events"]) == 2 and (checkout / "blocked").exists():
                                break
                            await asyncio.sleep(.02)
                    assert [e["signal"] for e in early["events"]] == ["survived", "slow_kill"]
                    assert [e["verdict"] for e in early["events"]] == ["survived", "killed"]
                    assert early["events"][1]["wall_time_seconds"] >= .3
                    assert early["state"] == "running"
                    assert early["completed"] == 2
                    assert early["exit_code"] is None
                    assert early["identity"]["checkout"] == str(checkout)
                    assert len(early["identity"]["revision"]) == 40
                    assert all(e["identity"] == early["identity"] for e in early["events"])
                    assert [e["mutant_id"] for e in early["events"]] == [0, 1]
                    for event in early["events"]:
                        assert event["file_path"] == str(checkout / "subject.py")
                        assert event["module_name"] == "subject"
                        assert event["lineno"] in (2, 7)
                        assert event["col_offset"] == 12
                        assert event["original_op"] == "assignment"
                        assert event["replacement_op"] == "rhs_to_none"
                        assert event["wall_time_seconds"] >= 0
                        seen.add((*event["identity"].values(), event["mutant_id"]))
                    assert len(seen) == 2
                    assert not (checkout / "release").exists()
                    assert (checkout / "slow-behavior-failed").exists()
                    raw = [json.loads(line) for line in
                           (checkout / "events.jsonl").read_text().splitlines()]
                    assert len(raw) == 2 and all(r["schema_version"] == 2 for r in raw)
                    assert raw[1]["verdict"] == "killed"
                    await asyncio.sleep(.05)
                    assert len(notices) >= 2 and set(notices) == {URI}
                    count = len(notices)
                    await client.unsubscribe_resource(URI)
                    await client.subscribe_resource(URI)
                    await asyncio.sleep(.1)
                    assert len(notices) == count
                    repeated = await snapshot()
                    assert repeated == early
                    for event in repeated["events"]:
                        seen.add((*event["identity"].values(), event["mutant_id"]))
                    assert len(seen) == 2
                    (checkout / "release").touch()
                    async with asyncio.timeout(15):
                        while len((await snapshot())["events"]) != 3:
                            await asyncio.sleep(.02)
                    async with asyncio.timeout(15):
                        while (final := await snapshot())["state"] != "process-exited":
                            await asyncio.sleep(.02)
                    assert final["exit_code"] == 1
                    assert final["completed"] == 3
                    assert final["counts"] == dict(killed=2, survived=1, timeout=0, error=0)
                    assert not final["completion_verified"]
            # A new stdio connection gets a fresh checkout/run, not old results.
            fresh = tmp_path / "fresh"
            prepare(fresh)
            params.args[-1] = str(fresh)
            notices.clear()
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer, message_handler=handler) as client:
                    await client.initialize()
                    result = await client.read_resource(URI)
                    initial = json.loads(result.contents[0].text)
                    assert initial["events"] == []
                    assert initial["identity"]["run"] != early["identity"]["run"]
                    assert initial["identity"]["checkout"] == str(fresh)
                    await asyncio.sleep(.1)
                    assert notices == []
                    assert not (fresh / "events.jsonl").exists()
                    await client.subscribe_resource(URI)
                    async with asyncio.timeout(25):
                        while True:
                            replay = json.loads((await client.read_resource(URI)).contents[0].text)
                            if len(replay["events"]) == 2 and (fresh / "blocked").exists():
                                break
                            await asyncio.sleep(.02)
                    assert replay["identity"] == initial["identity"]
                    assert [e["signal"] for e in replay["events"]] == ["survived", "slow_kill"]
                    for event in replay["events"]:
                        seen.add((*event["identity"].values(), event["mutant_id"]))
                    assert len(seen) == 4  # Reused mutant integers, different run scope.
                    (fresh / "release").touch()
        try:
            asyncio.run(check())
        finally:
            (checkout / "release").touch()


def describe_progress_and_stream_boundaries():
    @pytest.mark.parametrize("code,truncated,state,count", [
        (0, False, "process-exited", 1), (1, False, "process-exited", 1),
        (2, False, "failed", 0), (-15, False, "failed", 0),
        (0, True, "failed", 0),
    ])
    def it_never_treats_exit_or_partial_output_as_verified_completion(code, truncated, state, count):
        identity = RunIdentity("/fixture", "abc", "run")
        projection = Projection(identity, .1)
        assert json.loads(projection.snapshot())["state"] == "idle"
        assert not projection.accept(record(), identity)
        projection.start()
        projection.accept(record(), identity)
        projection.finish(code, truncated=truncated)
        snapshot = json.loads(projection.snapshot())
        assert snapshot["state"] == state
        assert snapshot["exit_code"] == code
        assert snapshot["completed"] == count
        assert not snapshot["completion_verified"]
        assert not projection.accept(record() | {"mutant_id": 1}, identity)

    def it_drops_superseded_feedback_and_rejects_late_rows():
        identity = RunIdentity("/fixture", "abc", "run")
        projection = Projection(identity, .1)
        projection.start()
        projection.accept(record(), identity)
        projection.supersede()
        assert not projection.accept(record() | {"mutant_id": 1}, identity)
        snapshot = json.loads(projection.snapshot())
        assert snapshot["state"] == "superseded"
        assert snapshot["events"] == []
        assert snapshot["completed"] == 0

    def it_buffers_partial_utf8_lines_deduplicates_and_whitelists_metadata(tmp_path):
        from examples.leela_synthetic.projection import JsonlTail

        identity = RunIdentity("/fixture", "abc", "run")
        projection = Projection(identity, .1)
        projection.start()
        tail = JsonlTail()
        path = tmp_path / "events.jsonl"
        assert tail.read(path, projection) == 0
        row = record() | {"module_name": "sübject", "private_error": "SECRET"}
        line = (json.dumps(row, ensure_ascii=False) + "\n").encode()
        split = line.index("ü".encode()) + 1
        path.write_bytes(line[:split])
        assert tail.read(path, projection) == 0
        with path.open("ab") as stream:
            stream.write(line[split:] + line)
        assert tail.read(path, projection) == 1
        assert tail.read(path, projection) == 0
        assert len(projection.events) == 1
        assert "SECRET" not in projection.snapshot()
        assert not tail.pending
        path.write_bytes(b"")
        with pytest.raises(ValueError, match="truncated"):
            tail.read(path, projection)

    def it_rejects_conflicting_duplicates_instead_of_changing_a_verdict():
        identity = RunIdentity("/fixture", "abc", "run")
        projection = Projection(identity, .1)
        projection.start()
        projection.accept(record(), identity)
        with pytest.raises(ValueError, match="conflicting duplicate"):
            projection.accept(record("timeout"), identity)

    @pytest.mark.parametrize("threshold", [True, 0, -1, float("nan"), float("inf")])
    def it_requires_a_positive_finite_soft_threshold(threshold):
        with pytest.raises(ValueError, match="finite and positive"):
            Projection(RunIdentity("/fixture", "abc", "run"), threshold)


def describe_synthetic_checkout_boundary():
    @pytest.mark.parametrize("change", ["used", "edited"])
    def it_refuses_to_revive_a_used_or_edited_checkout(tmp_path, change):
        import subprocess

        pytest.importorskip("mcp")
        checkout = tmp_path / "synthetic"
        prepare(checkout)
        if change == "used":
            (checkout / "events.jsonl").write_text("")
        else:
            (checkout / "subject.py").write_text("raise RuntimeError('PRIVATE')")
        result = subprocess.run([
            sys.executable, "-m", "examples.leela_synthetic.probe", "serve", str(checkout),
        ], cwd=ROOT, capture_output=True, timeout=5)
        assert result.returncode != 0
        assert result.stdout == b""
        assert b"PRIVATE" not in result.stderr
        assert not (checkout / "producer.log").exists()
