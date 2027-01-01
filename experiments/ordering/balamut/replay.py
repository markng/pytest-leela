"""Paired PyMutBench replay. Run with Python >=3.12 from the repository root."""

import csv
import gzip
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from ..rank import rank

DATA = Path(__file__).parent / "data"
METHODS = [
    "baseline",
    "random",
    "cheap",
    "cheap-no-known",
    "cheap-no-rate",
    "cheap-no-boundary",
    "cheap-no-coverage",
    "sparse",
    "change",
    "change-sparse",
    "change-cheap",
    "adaptive",
    "cost",
    "learned",
    "change-boundary",
]


def load(name):
    with gzip.open(DATA / (name + ".jsonl.gz")) as stream:
        return list(map(json.loads, stream))


def features(r):
    return {
        "id": r["id"],
        "op": r["operator"].split(":", 1)[-1].replace("->", ">"),
        "coverage": r["coverage"],
        "changed": r["changed"],
        "path": r["path"],
        "line": r["line"],
    }


def schedule(rows, method, history, seed):
    base = "cheap" if method in ("adaptive", "change-cheap") else method
    if base in ("sparse", "change", "change-sparse"):
        return sorted(
            range(len(rows)),
            key=lambda i: (
                base != "sparse" and not rows[i]["changed"],
                rows[i]["coverage"] if base != "change" else 0,
            ),
        )
    if method == "change-boundary":
        order = rank(rows, "cheap-no-rate", history, {}, seed)
        return sorted(order, key=lambda i: not rows[i]["changed"])
    if base == "learned":
        # Bernoulli/categorical naive Bayes with Laplace smoothing.
        counts = defaultdict(lambda: [1, 1])

        def terms(r):
            return (r["op"], min(4, r["coverage"].bit_length()), r["changed"])

        for h in history:
            for term in enumerate(terms(h)):
                counts[term][h["y"]] += 1

        def odds(i):
            return math.prod(
                counts[t][1] / counts[t][0] for t in enumerate(terms(rows[i]))
            )

        # Prior odds and per-feature denominators are constant within a run.
        return sorted(range(len(rows)), key=odds, reverse=True)
    if base == "cost":
        groups = defaultdict(list)
        for h in history:
            groups[h["op"]].append(h)
        typical = median([h["seconds"] for h in history]) if history else 1

        def score(i):
            prior = groups[rows[i]["op"]]
            return (sum(h["y"] for h in prior) + 1) / (
                sum(h["seconds"] for h in prior) + 5 * typical or 1
            )

        return sorted(range(len(rows)), key=score, reverse=True)
    order = rank(rows, base, history, {}, seed)
    if method == "change-cheap":
        order.sort(key=lambda i: not rows[i]["changed"])
    return order


def replay(case, method, history, seed):
    source = case["rows"]
    known = {h["id"] for h in history if h["y"]}
    start = time.perf_counter()
    rows = [features(r) for r in source]
    order = schedule(rows, method, history, seed)
    overhead = time.perf_counter() - start
    assert sorted(order) == list(range(len(source)))
    events = []
    seconds = 0
    while order:
        i = order.pop(0)
        r = source[i]
        seconds += r["seconds"]
        events.append((r, seconds + overhead))
        if method == "adaptive" and r["status"] == "survived":
            start = time.perf_counter()
            order.sort(
                key=lambda j: (
                    rows[j]["path"] != r["path"] or abs(rows[j]["line"] - r["line"]) > 2
                )
            )
            overhead += time.perf_counter() - start
    total = seconds + overhead
    out = {
        "bug": case["bug"],
        "method": method,
        "seed": seed,
        "total": total,
        "overhead": overhead,
        "order": [r["index"] for r, _ in events],
    }
    survivors = {}
    for slot, (r, t) in enumerate(events, 1):
        if r["status"] == "survived":
            survivors.setdefault(r["aid"], (slot, t, r))
    for label, predicate in [
        ("s", lambda r: True),
        ("covered", lambda r: r["coverage"] > 0),
        ("new", lambda r: r["id"] not in known),
        ("w", lambda r: r["witness"]),
        ("pre", lambda r: r["pre"] == "yes"),
    ]:
        hits = [
            (slot, t, k)
            for k, (slot, t, r) in enumerate(survivors.values(), 1)
            if predicate(r)
        ]
        out[label + "10"] = int(bool(hits and hits[0][0] <= 10))
        out[label + "3s"] = int(bool(hits and hits[0][2] <= 3))
        if hits:
            out[label + "First"] = hits[0][1]
            out[label + "Slot"] = hits[0][0]
            out[label + "AUC"] = 1 - mean(t for _, t, _ in hits) / total
            for q in (50, 90, 95):
                out[label + str(q) + "pct"] = hits[math.ceil(q * len(hits) / 100) - 1][
                    1
                ]
            for q in range(0, 101, 5):
                out[label + "@" + str(q)] = sum(
                    t <= q * total / 100 + 1e-9 for _, t, _ in hits
                ) / len(hits)
    return out


def simulate(cases):
    history = defaultdict(list)
    for case in sorted(cases, key=lambda c: c["date"]):
        if any(
            r["status"] in ("unjudged", "gated_out") or r.get("coverage") is None
            for r in case["rows"]
        ):
            continue
        past = history[case["project"]]
        prior = [r for r in past if r["date"] < case["date"]]
        for method in METHODS:
            for seed in range(17, 47 if method == "random" else 18):
                yield replay(case, method, prior, seed)
        for r in case["rows"]:
            if r["status"] in ("survived", "killed"):
                past.append(
                    dict(
                        features(r),
                        y=int(r["status"] == "survived"),
                        seconds=r["seconds"],
                        date=case["date"],
                    )
                )


def summarize(name):
    cases = load(name)
    results = list(simulate(cases))
    (DATA / (name + "-runs.jsonl.gz")).write_bytes(
        gzip.compress(
            "".join(
                json.dumps(r, separators=(",", ":")) + "\n" for r in results
            ).encode(),
            mtime=0,
        )
    )
    keys = ["total", "overhead"] + [
        label + key
        for label in ["s", "covered", "new", "w", "pre"]
        for key in ["First", "Slot", "50pct", "90pct", "95pct", "AUC", "10", "3s"]
    ]
    if name == "current":
        keys = [k for k in keys if not k.startswith("pre")]
        reference = [
            case for case in cases if not any(r.get("local") for r in case["rows"])
        ]
        write_summary("current-reference", list(simulate(reference)), keys)
    write_summary(name, results, keys)


def write_summary(name, results, keys):
    with (DATA / (name + ".csv")).open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["method", *keys])
        for method in METHODS:
            runs = [r for r in results if r["method"] == method]
            writer.writerow(
                [method, *[round(mean(r[k] for r in runs if k in r), 7) for k in keys]]
            )


if __name__ == "__main__":
    for name in sys.argv[1:]:
        summarize(name)
