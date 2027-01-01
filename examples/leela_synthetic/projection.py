"""One immutable generation; soft duration annotation is not a verdict."""
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path


@dataclass(frozen=True)
class RunIdentity:
    checkout: str
    revision: str
    run: str


@dataclass(frozen=True)
class Feedback:
    identity: RunIdentity
    mutant_id: int
    file_path: str
    module_name: str
    lineno: int
    col_offset: int
    original_op: str
    replacement_op: str
    verdict: str
    wall_time_seconds: float
    signal: str


class Projection:
    def __init__(self, identity: RunIdentity, threshold: float):
        if type(threshold) not in (int, float) or not math.isfinite(threshold) or threshold <= 0:
            raise ValueError("threshold must be finite and positive")
        self.identity = identity
        self.threshold = threshold
        self.seen: dict[int, Feedback] = {}
        self.events: list[Feedback] = []
        self.state = "idle"
        self.exit_code: int | None = None

    def start(self) -> None:
        if self.state != "idle":
            raise ValueError("generation already started")
        self.state = "running"

    def finish(self, exit_code: int, *, truncated: bool = False) -> None:
        if self.state != "running":
            raise ValueError("generation is not running")
        self.exit_code = exit_code
        # Exit 1 is expected for a survivor, but never proves completeness.
        self.state = "process-exited" if exit_code in (0, 1) and not truncated else "failed"
        if self.state == "failed":
            self.events.clear()

    def supersede(self) -> None:
        self.state = "superseded"
        self.events.clear()

    def accept(self, record: dict, identity: RunIdentity) -> bool:
        if identity != self.identity or self.state != "running":
            return False
        if type(record.get("schema_version")) is not int or record["schema_version"] != 2:
            raise ValueError("requires released JSONL schema v2")
        mutant_id = record["mutant_id"]
        seconds = record["wall_time_seconds"]
        if type(mutant_id) is not int or mutant_id < 0:
            raise ValueError("invalid mutant id")
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError("invalid elapsed time")
        verdict = record["verdict"]
        if verdict not in {"killed", "survived", "timeout", "error"}:
            raise ValueError("unknown verdict")
        source = Path(record["file_path"])
        if source != Path(self.identity.checkout) / "subject.py":
            raise ValueError("source outside the synthetic target")
        for field in ("lineno", "col_offset"):
            if type(record[field]) is not int or record[field] < (1 if field == "lineno" else 0):
                raise ValueError("invalid source coordinate")
        for field in ("module_name", "original_op", "replacement_op"):
            if not isinstance(record[field], str):
                raise ValueError("invalid source/operator metadata")
        signal = ("slow_kill" if verdict == "killed" and seconds >= self.threshold
                  else verdict)
        event = Feedback(
            self.identity, mutant_id, str(source), record["module_name"],
            record["lineno"], record["col_offset"], record["original_op"],
            record["replacement_op"], verdict, seconds, signal,
        )
        if mutant_id in self.seen:
            if self.seen[mutant_id] != event:
                raise ValueError("conflicting duplicate mutant")
            return False
        self.seen[mutant_id] = event
        self.events.append(event)
        return True

    def snapshot(self) -> str:
        counts = {verdict: sum(e.verdict == verdict for e in self.events)
                  for verdict in ("killed", "survived", "timeout", "error")}
        return json.dumps({"identity": asdict(self.identity), "state": self.state,
                           "exit_code": self.exit_code, "completed": len(self.events),
                           "counts": counts, "completion_verified": False,
                           "soft_time_threshold_seconds": self.threshold,
                           "events": [asdict(event) for event in self.events]}, allow_nan=False)


class JsonlTail:
    """Append-only synthetic output; retain an incomplete UTF-8/JSON line."""

    def __init__(self):
        self.offset = 0
        self.pending = b""

    def read(self, path: Path, projection: Projection) -> int:
        try:
            with path.open("rb") as stream:
                if stream.seek(0, 2) < self.offset:
                    raise ValueError("synthetic event file truncated")
                stream.seek(self.offset)
                chunk = stream.read()
        except FileNotFoundError:
            if self.offset:
                raise ValueError("synthetic event file disappeared") from None
            return 0
        self.offset += len(chunk)
        self.pending += chunk
        added = 0
        while b"\n" in self.pending:
            line, self.pending = self.pending.split(b"\n", 1)
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("expected JSON object")
            added += projection.accept(row, projection.identity)
        return added
