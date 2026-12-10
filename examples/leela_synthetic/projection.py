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
        if not math.isfinite(threshold) or threshold <= 0:
            raise ValueError("threshold must be finite and positive")
        self.identity = identity
        self.threshold = threshold
        self.seen: set[int] = set()
        self.events: list[Feedback] = []

    def accept(self, record: dict, identity: RunIdentity) -> bool:
        if identity != self.identity:
            return False
        if record.get("schema_version") != 2:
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
        if mutant_id in self.seen:
            return False
        self.seen.add(mutant_id)
        signal = ("slow_kill" if verdict == "killed" and seconds >= self.threshold
                  else verdict)
        self.events.append(Feedback(
            self.identity, mutant_id, str(source), record["module_name"],
            record["lineno"], record["col_offset"], record["original_op"],
            record["replacement_op"], verdict, seconds, signal,
        ))
        return True

    def snapshot(self) -> str:
        return json.dumps({"identity": asdict(self.identity),
                           "soft_time_threshold_seconds": self.threshold,
                           "events": [asdict(event) for event in self.events]})
