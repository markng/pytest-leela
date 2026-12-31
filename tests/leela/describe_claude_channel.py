import fcntl
import json
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHANNEL = ROOT / "examples" / "leela_claude_channel" / "channel.py"

pytest.importorskip("mcp")

def describe_claude_channel_stdio():
    @pytest.mark.parametrize("opt_in", [False, True])
    def it_delivers_each_new_actionable_mutation_once_but_does_not_replay(opt_in):
        with tempfile.TemporaryDirectory() as d:
            checkout = Path(d)
            events = checkout / "events"
            events.mkdir()
            journal = events / "status.jsonl"
            path = events / ("a" * 32 + ".jsonl")
            journal.write_text(json.dumps({"watch": "running", "run_id": "a" * 32, "revision": "b" * 40}) + "\n")

            def row(mutant, verdict):
                return {"schema_version": 2, "mutant_id": mutant, "lineno": 1, "col_offset": 0,
                        "wall_time_seconds": 3.0, "assertion_backed": verdict == "killed",
                        "verdict": verdict, "file_path": str(checkout / "fixture.py"),
                        "module_name": "fixture", "original_op": "Eq", "replacement_op": "NotEq"}

            def append(event):
                with path.open("a") as stream:
                    stream.write(json.dumps(event) + "\n")

            with (events / "lock").open("wb") as lease:
                fcntl.flock(lease, fcntl.LOCK_EX)
                append(row(9, "survived"))
                with subprocess.Popen(
                    [sys.executable, str(CHANNEL),
                     "--checkout", d, "--status", str(journal), "--events-dir", str(events)]
                    + (["--wake-slow-kills"] if opt_in else []),
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    cwd=ROOT, bufsize=0,
                ) as p:
                    assert p.stdin and p.stdout

                    def send(**args):
                        p.stdin.write((json.dumps({"jsonrpc": "2.0"} | args) + "\n").encode())

                    def read(timeout=5.0):
                        end = time.monotonic() + timeout
                        buf = b""
                        while time.monotonic() < end:
                            if not select.select([p.stdout], [], [], max(0, end - time.monotonic()))[0]:
                                return None
                            piece = p.stdout.read(1)
                            assert piece, "channel closed unexpectedly"
                            buf += piece
                            if piece == b"\n":
                                return json.loads(buf)
                        return None

                    try:
                        send(id=1, method="initialize", params={"protocolVersion": "2025-11-25"})
                        assert read(20)["result"]["capabilities"] == {"experimental": {"claude/channel": {}}}
                        send(method="notifications/initialized")
                        # Do not rely on a fixed sleep for the MCP subprocess to start.
                        # A replay of mutant 9 would fail the first ID assertion below.
                        assert read(0.01 if opt_in else 1.0) is None
                        for mutant, verdict in [(10, "survived"), (11, "timeout"), (12, "killed")]:
                            event = row(mutant, verdict)
                            append(event)
                            if verdict == "killed" and not opt_in:
                                assert read(2.2) is None
                            else:
                                m = read()
                                assert m["method"] == "notifications/claude/channel"
                                assert m["params"]["meta"]["mutant_id"] == str(mutant)
                                assert m["params"]["meta"]["signal"] == ("slow_kill" if verdict == "killed" else verdict)
                            append(event)
                        assert read(2.2) is None  # Duplicates and periodic refetch do not wake.
                        append(row(20, "survived"))
                        append(row(21, "timeout"))
                        batch = read()
                        assert batch["params"]["meta"]["event_count"] == "2"
                        assert "1 survived, 1 timeout" in batch["params"]["content"]
                        assert read(0.25) is None

                        append(row(22, "survived"))
                        assert read(0.2) is None  # Send is deferred past the next change.
                        with journal.open("a") as stream:
                            stream.write(json.dumps({"watch": "superseded"}) + "\n")
                        assert read(1.6) is None  # Never post the stale pending finding.
                        send(id=2, method="ping")
                        assert read()["result"] == {}
                    finally:
                        p.stdin.close()
                        try:
                            p.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            p.kill()
                            p.wait()
                    assert p.returncode == 0
