"""Compare actual serialized LLM inputs offline. No requests leave the machine."""

import json
import subprocess
import sys

from .bench import DATA, load
from .llm import batches, request


def profile(project):
    sample = load(project + "-pilot")
    assert (
        subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        == sample["meta"]["revision"]
    )
    results = {}
    for group in ("function", "class", "module"):
        groups = list(batches(sample["rows"], group, 8))
        requests = [request(batch, "profile") for batch in groups]
        results[group] = {
            "batches": len(groups),
            "candidates": sum(map(len, groups)),
            "input_bytes": sum(
                len(json.dumps(r["messages"]).encode()) for r in requests
            ),
            "multiple_functions": sum(len({r["scope"] for r in b}) > 1 for b in groups),
            "batches_with_tests": sum(
                bool(json.loads(r["messages"][1]["content"])["tests"]) for r in requests
            ),
            "batches_with_fixtures": sum(
                bool(json.loads(r["messages"][1]["content"])["fixtures"])
                for r in requests
            ),
        }
    (DATA / (project + "-batches.txt")).write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    profile(sys.argv[1])
