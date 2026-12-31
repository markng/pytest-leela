"""Measure both cache states using an already captured inventory in its checkout."""

import json
import subprocess
import sys
import time

from .bench import DATA, load
from .llm import predict


def measure(project):
    sample = load(project + "-pilot")
    assert (
        subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        == sample["meta"]["revision"]
    )
    for phase in ("cold", "warm"):
        meta = {}
        start = time.perf_counter()
        predict(sample["rows"], meta)
        meta["elapsed"] = time.perf_counter() - start
        name = (
            project
            + "-"
            + meta["model"].split("/")[-1]
            + "-"
            + meta["group"]
            + "-"
            + phase
        )
        print(name, len(meta["scores"]), meta["elapsed"], flush=True)
        (DATA / (name + ".json")).write_text(json.dumps(meta, indent=2) + "\n")


if __name__ == "__main__":
    measure(sys.argv[1])
