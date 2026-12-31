"""Matched live comparisons, including only IDs with independent witnesses in a separate metric."""

import csv
import json
import statistics
from collections import defaultdict

from .bench import DATA, PROJECTS, load
from .rank import labelled
from .replay import audit, measure


def witnessed(project):
    path = DATA / (project + "-witness.txt")
    if not path.exists():
        return set()
    probes = json.loads(path.read_text())
    reference = probes.pop("None")
    assert reference["exit"] == 0 and not reference["error"]
    return {
        int(index)
        for index, r in probes.items()
        if r["exit"] == 0
        and (r["witness"], r["error"]) != (reference["witness"], reference["error"])
    }


def first_witness(run, indices):
    return next(
        (
            event["end"]
            for event in run["events"]
            if event["verdict"] == "survived" and event["index"] in indices
        ),
        None,
    )


def main():
    results = []
    for p in PROJECTS:
        indices = witnessed(p)
        runs = sorted(DATA.glob(p + "-*-?-*.json.gz"))
        if not runs:
            continue
        prior = labelled(load(p + "-history"))
        for file in runs:
            name = file.name[:-8]
            strategy, repeat, phase = name[len(p) + 1 :].rsplit("-", 2)
            if strategy == "baseline":
                continue
            reference = f"{p}-baseline-{repeat}-{phase}"
            if not (DATA / (reference + ".json.gz")).exists():
                reference = p + "-pilot"
            base, run = load(reference), load(name)
            diff = audit(base, run)
            a, b = measure(base, prior), measure(run, prior)
            a["witness"] = first_witness(base, indices)
            b["witness"] = first_witness(run, indices)
            row = {
                "project": p,
                "strategy": strategy,
                "repeat": repeat,
                "phase": phase,
                "reference": reference,
                "seed": run["meta"].get("test_seed"),
                "inventory_changes": sum(
                    x is None or y is None or x[0] != y[0] for x, y in diff.values()
                ),
                "selector_changes": sum(x[1] != y[1] for x, y in diff.values() if x and y),
                "verdict_changes": sum(x[2] != y[2] for x, y in diff.values() if x and y),
            }
            for k in (
                "first",
                "new_first",
                "witness",
                "t50",
                "t90",
                "t95",
                "auc",
                "total",
            ):
                row[k + "_base"] = a[k]
                row[k + "_run"] = b[k]
                row[k + "_delta"] = (
                    None if a[k] is None or b[k] is None else b[k] - a[k]
                )
            results.append(row)
    with (DATA / "paired.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    groups = defaultdict(list)
    for row in results:
        groups[row["project"], row["strategy"], row["phase"]].append(row)
    for key, group in groups.items():
        deltas = [row["first_delta"] for row in group if row["first_delta"] is not None]
        if deltas:
            print(
                *key,
                "earlier",
                sum(d < 0 for d in deltas),
                "of",
                len(deltas),
                "median delta",
                round(statistics.median(deltas), 2),
            )


if __name__ == "__main__":
    main()
