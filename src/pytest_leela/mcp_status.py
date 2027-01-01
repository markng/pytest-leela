"""Read-only projection of #57 status stdout and released mutant JSONL v2.

No subprocesses, project imports, writes, or client-selected filesystem paths.
"""
from __future__ import annotations

import fcntl
import json
import math
from pathlib import Path
import re
from typing import Any


def rows(path: Path) -> list[dict[str, Any]]:
    """Only complete lines; partial writes are not records."""
    if path.is_symlink():
        raise ValueError("symlink input")
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return []
    result = []
    for line in data.split(b"\n")[:-1]:
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError("expected JSON object")
        result.append(record)
    return result


class Status:
    def __init__(self, checkout: Path, journal: Path, events: Path, threshold: float):
        if not math.isfinite(threshold) or threshold <= 0:
            raise ValueError("soft threshold must be finite and positive")
        self.checkout = checkout.resolve(strict=True)
        self.journal = journal.absolute()
        self.events = events.resolve(strict=True)
        self.threshold = threshold

    def snapshot(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "state": "unknown", "identity": None, "events": [],
            "soft_time_threshold_seconds": self.threshold,
            "completion_verified": False,
        }
        try:
            self._read(result)
            # Invalidation racing the JSONL read must win.
            latest = rows(self.journal)
            if result["identity"] is not None:
                last = latest[-1] if latest else {}
                if (last.get("watch") not in {"running", "process-exited"}
                        or last.get("run_id") != result["identity"]["run"]
                        or last.get("revision") != result["identity"]["revision"]):
                    result.update(state="unknown", events=[])
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            # Filesystem and decoder exceptions can contain private paths or
            # source data. The resource exposes only a stable safe diagnostic.
            result.update(state="unknown", events=[], diagnostic="status input unavailable or invalid")
        return result

    def _read(self, result: dict[str, Any]) -> None:
        # #57 owns this lock for its whole lifetime. Never revive a dead journal.
        lock = self.events / "lock"
        if lock.is_symlink():
            raise ValueError("symlink watcher lock")
        try:
            with lock.open("rb") as stream:
                try:
                    fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass  # An exclusive watcher still owns the seam.
                else:
                    fcntl.flock(stream, fcntl.LOCK_UN)
                    return
        except FileNotFoundError:
            return
        statuses = rows(self.journal)
        if not statuses:
            return
        current = statuses[-1]
        state = current.get("watch")
        if state not in {"running", "process-exited"}:
            result["state"] = state if state in {"superseded", "unknown"} else "unknown"
            return
        run, revision = current["run_id"], current["revision"]
        if not isinstance(run, str) or not re.fullmatch(r"[a-f0-9]{32}", run):
            raise ValueError("invalid watcher run id")
        if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40,64}", revision):
            raise ValueError("invalid revision")
        identity = {"checkout": str(self.checkout), "revision": revision, "run": run}
        result.update(state=state, identity=identity,
                      scope=current.get("scope"), selection_reason=current.get("selection_reason"))
        if state == "process-exited":
            result["exit_code"] = current.get("exit_code")
            if type(current.get("exit_code")) is not int or current["exit_code"] not in (0, 1):
                result["state"] = "unknown"
                return
        path = self.events / f"{run}.jsonl"
        if state == "process-exited" and current.get("events") != str(path):
            raise ValueError("events path does not match run")
        seen: dict[int, dict[str, Any]] = {}
        for record in rows(path):
            self.validate(record)
            mutant = record["mutant_id"]
            if mutant in seen:
                if seen[mutant] != record:
                    raise ValueError("conflicting duplicate mutant")
                continue
            seen[mutant] = record
            verdict = record["verdict"]
            signal = ("slow_kill" if verdict == "killed"
                      and record.get("assertion_backed") is True
                      and record["wall_time_seconds"] >= self.threshold else verdict)
            result["events"].append(dict(record, identity=identity, signal=signal))

    def validate(self, record: dict[str, Any]) -> None:
        if type(record.get("schema_version")) is not int or record["schema_version"] != 2:
            raise ValueError("requires JSONL v2")
        for name, minimum in (("mutant_id", 0), ("lineno", 1), ("col_offset", 0)):
            if type(record.get(name)) is not int or record[name] < minimum:
                raise ValueError(f"invalid {name}")
        seconds: Any = record.get("wall_time_seconds")
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError("invalid elapsed time")
        if record.get("verdict") not in {"survived", "killed", "timeout", "error"}:
            raise ValueError("invalid verdict")
        for name in ("file_path", "module_name", "original_op", "replacement_op"):
            if not isinstance(record.get(name), str):
                raise ValueError(f"invalid {name}")
        source = Path(record["file_path"])
        if not source.is_absolute() or ".." in source.parts or not source.resolve().is_relative_to(self.checkout):
            raise ValueError("source outside checkout")
        if "assertion_backed" in record and type(record["assertion_backed"]) is not bool:
            raise ValueError("invalid assertion evidence")
