"""Trace audit and right-continuous discovery curves, times in seconds."""

import csv
import json
import math
import time
from collections import Counter

from .bench import DATA, PROJECTS, load
from .rank import HISTORY, STATIC, adapt, labelled, rank

STRATEGIES = [
    "baseline",
    "random",
    "cheap",
    "cheap-no-known",
    "cheap-no-rate",
    "cheap-no-boundary",
    "cheap-no-coverage",
    "static",
    "history",
    "combined",
    "static-heavy",
    "history-heavy",
    "cost",
    "learned",
    "learned-cost",
    "adaptive",
    *STATIC,
    *HISTORY,
    *("without-" + key for key in STATIC + HISTORY),
]


def inventory(run):
    rows = {r["index"]: r for r in run["rows"]}
    assert len(rows) == len(run["rows"]) == len({r["id"] for r in run["rows"]})
    assert sorted(rows) == sorted(e["index"] for e in run["events"])
    return {
        rows[e["index"]]["id"]: (
            e["index"],
            sorted(rows[e["index"]]["tests"]),
            e["verdict"],
        )
        for e in run["events"]
    }


def audit(base, run):
    expected, actual = inventory(base), inventory(run)
    assert base["meta"]["revision"] == run["meta"]["revision"]
    assert base["meta"]["pruned"] == run["meta"]["pruned"]
    return {
        k: [expected.get(k), actual.get(k)]
        for k in sorted(expected.keys() | actual.keys())
        if expected.get(k) != actual.get(k)
    }


def replay(base, strategy, history, seed=17, hints=None):
    rows = base["rows"]
    events = base["events"]
    meta = base["meta"]
    assert [r["index"] for r in rows] == [e["index"] for e in events]
    extra = {} if hints is None else {"scores": hints["scores"]}
    start = time.perf_counter()
    order = rank(rows, strategy, history, extra, seed)
    overhead = time.perf_counter() - start + (hints["elapsed"] if hints else 0)
    assert sorted(order) == list(range(len(rows)))
    clock = meta["ready"] - meta["ordering"] + overhead
    timeline = []
    while order:
        i = order.pop(0)
        e = events[i]
        clock += e["end"] - (events[i - 1]["end"] if i else meta["ready"])
        timeline.append(dict(e, end=clock))
        if strategy == "adaptive" and e["verdict"] == "survived":
            start = time.perf_counter()
            order = adapt(rows, i, order)
            elapsed = time.perf_counter() - start
            overhead += elapsed
            clock += elapsed
    return {
        "rows": rows,
        "events": timeline,
        "meta": dict(
            meta,
            total=clock + meta["total"] - events[-1]["end"],
            ordering=overhead,
            fallback=extra.get("fallback"),
        ),
    }


def measure(run, history):
    known = {r["id"] for r in history if r["y"]}
    rows = {r["index"]: r for r in run["rows"]}
    hits = [
        (e["end"], rows[e["index"]]["id"])
        for e in run["events"]
        if e["verdict"] == "survived"
    ]
    meta = run["meta"]
    counts = Counter(e["verdict"] for e in run["events"])
    result = dict(
        total=meta["total"],
        ordering=meta["ordering"],
        fallback=meta.get("fallback"),
        mutants=len(rows),
        **{k: counts[k] for k in ("killed", "timeout", "error", "survived")},
    )
    for label, points in [
        ("", hits),
        ("new_", [(t, k) for t, k in hits if k not in known]),
        ("known_", [(t, k) for t, k in hits if k in known]),
    ]:
        result[label + "n"] = len(points)
        result[label + "first"] = points[0][0] if points else None
        for q in (50, 90, 95):
            result[label + "t" + str(q)] = (
                points[math.ceil(q * len(points) / 100) - 1][0] if points else None
            )
        result[label + "auc"] = (
            sum(1 - t / meta["total"] for t, _ in points) / len(points)
            if points
            else None
        )
    result["curve"] = json.dumps([round(t, 6) for t, k in hits])
    result["new_curve"] = json.dumps([round(t, 6) for t, k in hits if k not in known])
    return result


def main():
    results = []
    diff = {}
    order_changes = {}
    for p in PROJECTS:
        base = load(p + "-pilot")
        history = (
            labelled(load(p + "-history"))
            if (DATA / (p + "-history.json.gz")).exists()
            else []
        )

        def record(
            kind, strategy, run, phase="", repeat=0, *, base=base, p=p, history=history
        ):
            changes = audit(base, run)
            # Compare selector multiplicity separately from collection order.
            swaps = {}
            for expected, observed in zip(base["rows"], run["rows"]):
                a, b = expected["tests"], observed["tests"]
                if a != b and sorted(a) == sorted(b):
                    swaps[expected["id"]] = [
                        (j, x, y) for j, (x, y) in enumerate(zip(a, b)) if x != y
                    ]
            if swaps:
                order_changes[f"{p}-{strategy}-{repeat}-{phase}"] = swaps
            if changes:
                diff[f"{p}-{strategy}-{repeat}-{phase}"] = changes
            results.append(
                dict(
                    project=p,
                    kind=kind,
                    strategy=strategy,
                    phase=phase,
                    repeat=repeat,
                    discrepancies=len(changes),
                    selector_order_changes=len(swaps),
                    **measure(run, history),
                )
            )

        for s in STRATEGIES:
            for seed in range(17, 47) if s == "random" else [17]:
                record("replay", s, replay(base, s, history, seed), repeat=seed)
        for file in sorted(DATA.glob(p + "-*.json")):
            hints = json.loads(file.read_text())
            if not hints["scores"]:
                continue
            for s in ["llm", "hybrid"]:
                record(
                    "replay",
                    s + "-" + hints["model"] + "-" + hints["group"],
                    replay(base, s, history, hints=hints),
                    file.stem.split("-")[-1],
                )
        for file in sorted(DATA.glob(p + "-*-?-*.json.gz")):
            name = file.name[:-8]
            strategy, repeat, phase = name[len(p) + 1 :].rsplit("-", 2)
            record("live", strategy, load(name), phase, int(repeat))
    with (DATA / "metrics.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(results)
    (DATA / "discrepancies.json").write_text(json.dumps(diff, indent=2) + "\n")
    (DATA / "selector-order.json").write_text(
        json.dumps(order_changes, indent=2) + "\n"
    )
    if diff:
        raise SystemExit("Investigate discrepancies.json before interpreting results")


if __name__ == "__main__":
    main()
