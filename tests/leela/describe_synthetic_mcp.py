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
        assert projection.accept(record(verdict, seconds), identity)
        assert projection.events[0].signal == signal
        assert projection.events[0].verdict == verdict
        assert "killing_test" not in projection.snapshot()

    def it_deduplicates_and_rejects_an_obsolete_generation():
        identity = RunIdentity("/fixture", "abc", "run")
        projection = Projection(identity, .1)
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
            Projection(identity, .1).accept(record() | changes, identity)


def describe_live_stdio_probe():
    def it_delivers_both_real_results_before_completion_without_replay(tmp_path):
        pytest.importorskip("mcp")
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        import mcp.types as types

        checkout = tmp_path / "synthetic"
        prepare(checkout)
        notices = []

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
                    assert early["identity"]["checkout"] == str(checkout)
                    assert len(early["identity"]["revision"]) == 40
                    assert all(e["identity"] == early["identity"] for e in early["events"])
                    assert not (checkout / "release").exists()
                    assert (checkout / "slow-behavior-failed").exists()
                    raw = [json.loads(line) for line in
                           (checkout / "events.jsonl").read_text().splitlines()]
                    assert len(raw) == 2 and all(r["schema_version"] == 2 for r in raw)
                    assert raw[1]["verdict"] == "killed"
                    await asyncio.sleep(.05)
                    assert notices == [URI, URI]
                    await client.unsubscribe_resource(URI)
                    await client.subscribe_resource(URI)
                    await asyncio.sleep(.1)
                    assert notices == [URI, URI]
                    assert await snapshot() == early
                    (checkout / "release").touch()
                    async with asyncio.timeout(15):
                        while len((await snapshot())["events"]) != 3:
                            await asyncio.sleep(.02)
                    assert len(notices) == 3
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
        try:
            asyncio.run(check())
        finally:
            (checkout / "release").touch()
