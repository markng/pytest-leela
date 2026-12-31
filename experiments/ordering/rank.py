"""Pure ranking on feature rows and earlier verified labels only."""

import math
import random
from collections import defaultdict

from .features import extract

STATIC = (
    "operator",
    "sparse",
    "complex",
    "boundary",
    "weak",
    "mock",
    "nested",
    "code_change",
    "test_change",
)
HISTORY = ("known", "near", "rate", "similar", "function")


def labelled(run):
    rows = {r["index"]: r for r in run["rows"]}
    return [
        dict(
            rows[e["index"]], y=int(e["verdict"] == "survived"), duration=e["duration"]
        )
        for e in run["events"]
        if e["verdict"] in ("killed", "survived")
    ]


def features(rows, history):
    tables = defaultdict(list)
    for h in history:
        for key in ("id", "op", "shape", "scope", "file"):
            tables[key, h["file"], h[key]].append(h)
    for r in rows:

        def matches(key, r=r):
            return tables[key, r["file"], r[key]]

        def rate(key):
            prior = matches(key)
            return (sum(x["y"] for x in prior) + 1) / (len(prior) + 5)

        scope = matches("scope")
        yield {
            "operator": float(r["node"] in ("Compare", "BoolOp", "IfExp")),
            "sparse": 1 / (1 + r["coverage"]),
            "complex": min(r["complexity"] / 10, 1),
            "boundary": float(r["boundary"]),
            "weak": 1 / (1 + r["assertions"]),
            "mock": min(1, r["mocks"] / 3),
            "nested": min(1, r["guard"] / 3),
            "code_change": float(
                bool(matches("file")) and not any(x["code"] == r["code"] for x in scope)
            ),
            "test_change": float(
                bool(scope) and not any(x["suite"] == r["suite"] for x in scope)
            ),
            "known": float(any(x["y"] for x in matches("id"))),
            "near": max(
                (
                    1 / (1 + abs(x["line"] - r["line"]))
                    for x in matches("file")
                    if x["y"]
                ),
                default=0,
            ),
            "rate": rate("op"),
            "similar": rate("shape"),
            "function": rate("scope"),
        }


def sigmoid(x):
    return 1 / (1 + math.exp(-x))


def logistic(history):
    """Small L2-regularized batch logistic regression, no current-run labels."""
    data = list(features(history, []))
    keys = STATIC[:-2]
    x = [[1] + [f[k] for k in keys] for f in data]
    w = [0.0] * (1 + len(keys))
    for _ in range(150):
        residual = [r["y"] - sigmoid(sumprod(w, v)) for r, v in zip(history, x)]
        w = [
            a + sumprod(residual, col) / max(1, len(x)) - 0.01 * a
            for a, col in zip(w, zip(*x))
        ]
    return lambda f: sigmoid(sumprod(w, [1] + [f[k] for k in keys]))


sumprod = math.sumprod


def rank(rows, strategy, history, meta, seed=17):
    indices = list(range(len(rows)))
    if strategy == "baseline":
        return indices
    if strategy == "random":
        random.Random(seed).shuffle(indices)
        return indices
    if strategy in (
        "cheap",
        "cheap-no-known",
        "cheap-no-rate",
        "cheap-no-boundary",
        "cheap-no-coverage",
    ):
        # No extra source parsing. Exact prior survivors, then smoothed
        # operator rates, boundary flips and lower coverage as tie breakers.
        survivors = {r["id"] for r in history if r["y"]}
        stats = defaultdict(lambda: [1, 5])
        for h in history:
            pair = stats[h["op"]]
            pair[0] += h["y"]
            pair[1] += 1

        def cheap(i):
            r = rows[i]
            wins, total = stats[r["op"]]
            return (
                strategy != "cheap-no-known" and r["id"] in survivors,
                wins / total if strategy != "cheap-no-rate" else 0,
                strategy != "cheap-no-boundary"
                and r["op"] in {"Lt>LtE", "LtE>Lt", "Gt>GtE", "GtE>Gt"},
                -r["coverage"] if strategy != "cheap-no-coverage" else 0,
            )

        return sorted(indices, key=cheap, reverse=True)
    extract(rows)
    signals = list(features(rows, history))
    if strategy in ("llm", "hybrid") and "scores" not in meta:
        from .llm import predict

        predict(rows, meta)
    if strategy in ("learned", "learned-cost"):
        if (
            len(history) < 40
            or min(sum(x["y"] == y for x in history) for y in (0, 1)) < 5
        ):
            meta["fallback"] = "insufficient labels"
            return indices
        model = logistic(history)

    def score(i):
        f = signals[i].copy()
        r = rows[i]
        if strategy in f:
            return f[strategy]
        estimated_seconds = 0.05 + r["seconds"] + 0.001 * len(r["tests"])
        if strategy in ("learned", "learned-cost"):
            return model(f) / (estimated_seconds if strategy == "learned-cost" else 1)
        if strategy.startswith("without-"):
            f[strategy[8:]] = 0
        static = sum(f[k] for k in STATIC) / len(STATIC)
        prior = (
            3 * f["known"] + f["near"] + f["rate"] + f["similar"] + f["function"]
        ) / 7
        if strategy == "static":
            return static
        if strategy == "history":
            return prior
        weight = {"static-heavy": 0.8, "history-heavy": 0.2}.get(strategy, 0.5)
        probability = weight * static + (1 - weight) * prior
        if strategy == "cost":
            return probability / estimated_seconds
        if strategy in ("llm", "hybrid"):
            value = meta["scores"].get(r["id"])
            if strategy == "llm":
                return -1 if value is None else value
            return probability if value is None else (value + probability) / 2
        if strategy not in (
            "combined",
            "adaptive",
            "static-heavy",
            "history-heavy",
        ) and not strategy.startswith("without-"):
            raise ValueError(strategy)
        return probability

    return sorted(indices, key=score, reverse=True)


def adapt(rows, index, remaining):
    current = rows[index]
    return sorted(
        remaining,
        key=lambda i: (
            rows[i]["file"] == current["file"] and rows[i]["scope"] == current["scope"],
            rows[i]["shape"] == current["shape"],
            rows[i]["line"] == current["line"] and rows[i]["file"] == current["file"],
        ),
        reverse=True,
    )
