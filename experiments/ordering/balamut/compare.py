"""Plot conditional discovery and quantify paired differences by project."""

import csv
import random
import sys
from collections import defaultdict
from statistics import fmean

from .replay import DATA, METHODS, load

COLORS = {
    "baseline": "#28364a",
    "random": "#8994aa",
    "cheap": "#1763c4",
    "change-sparse": "#b43f14",
    "change-cheap": "#047554",
    "learned": "#7e3aaf",
}


def plot(name, runs):
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="380" viewBox="0 0 960 380">',
        '<rect width="100%" height="100%" fill="white"/>',
        '<g font-family="sans-serif" font-size="14" fill="#24344d">',
    ]
    for i, (method, color) in enumerate(COLORS.items()):
        svg.append(
            f'<text x="{40 + 152 * i}" y="26" font-weight="bold" fill="{color}">{method}</text>'
        )
    for j, (key, title) in enumerate(
        [
            ("s", "Distinct survivors"),
            ("covered", "Covered survivors"),
            ("w", "Regression witnesses"),
        ]
    ):
        x = 46 + 316 * j
        svg.append(f'<text x="{x}" y="65" font-size="17">{title}</text>')
        for pct in range(0, 101, 25):
            y = 305 - pct * 2.2
            svg.append(
                f'<path d="M{x} {y}h250" stroke="#d4dce6"/><text x="{x - 5}" y="{y + 4}" text-anchor="end">{pct}</text><text x="{x + pct * 2.5}" y="329" text-anchor="middle">{pct}</text>'
            )
        for method, color in COLORS.items():
            group = [r for r in runs if r["method"] == method and key + "First" in r]
            points = " ".join(
                f"{x + pct * 2.5},{305 - 220 * fmean(r[key + '@' + str(pct)] for r in group):.2f}"
                for pct in range(0, 101, 5)
            )
            svg.append(
                f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2.4"/>'
            )
    svg.append(
        '<text x="480" y="363" text-anchor="middle">Elapsed replay time (%)  ·  vertical axis shows mean recall (%) on fixes with discoveries</text></g></svg>'
    )
    (DATA / (name + ".svg")).write_text("\n".join(svg))


def paired(name, runs):
    base = {r["bug"]: r for r in runs if r["method"] == "baseline"}
    metrics = ["sFirst", "sAUC", "coveredFirst", "coveredAUC", "wFirst", "wAUC", "w10"]
    if name == "published":
        metrics += ["preAUC", "pre10"]
    with (DATA / (name + "-paired.csv")).open("w") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["method", "metric", "bugs", "projects", "delta", "lo", "hi"])
        for method in METHODS[1:]:
            group = [r for r in runs if r["method"] == method]
            for key in metrics:
                by_bug = defaultdict(list)
                for r in group:
                    if key in r:
                        by_bug[r["bug"]].append(r[key] - base[r["bug"]][key])
                projects = defaultdict(list)
                for bug, ds in by_bug.items():
                    projects[bug.split("@")[0]].append(fmean(ds))
                blocks = [(sum(ds), len(ds)) for ds in projects.values()]
                rng = random.Random(17)

                def draw(rng=rng, blocks=blocks):
                    values, counts = zip(*rng.choices(blocks, k=len(blocks)))
                    return sum(values) / sum(counts)

                samples = sorted(draw() for _ in range(2000))
                estimate = sum(sum(ds) for ds in projects.values()) / len(by_bug)
                out.writerow(
                    [
                        method,
                        key,
                        len(by_bug),
                        len(blocks),
                        round(estimate, 6),
                        round(samples[49], 6),
                        round(samples[1949], 6),
                    ]
                )


if __name__ == "__main__":
    for name in sys.argv[1:]:
        runs = load(name + "-runs")
        plot(name, runs)
        paired(name, runs)
