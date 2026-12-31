"""Generate a compact comparison and step curves from the retained CSV."""

import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path

from .bench import DATA

ROOT = Path(__file__).parent
METRICS = (
    "first",
    "new_first",
    "t50",
    "t90",
    "t95",
    "auc",
    "new_auc",
    "ordering",
    "total",
)
COLORS = {
    "baseline": "#425371",
    "random": "#929bab",
    "combined": "#9454ba",
    "cheap": "#00796b",
    "history": "#d66316",
}


def median(rows, k):
    values = [float(r[k]) for r in rows if r[k]]
    return statistics.median(values) if values else None


def chart(groups):
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="715" viewBox="0 0 1000 715">',
        '<rect width="100%" height="100%" fill="white"/><g font-family="sans-serif" font-size="14" fill="#23384a">',
        '<text x="40" y="36" font-size="23" font-weight="bold">Fraction of verified survivors found over elapsed seconds</text>',
    ]
    for i, (label, c) in enumerate(COLORS.items()):
        x = 45 + i * 181
        svg.append(
            f'<path d="M{x} 68h26" stroke="{c}" stroke-width="4"/><text x="{x + 34}" y="73">{label}</text>'
        )
    for i, (p, kind, key, title) in enumerate(
        [
            ("python-slugify", "replay", "curve", "python-slugify · replay"),
            ("cachetools", "replay", "curve", "cachetools · replay"),
            (
                "python-slugify",
                "live",
                "curve",
                "python-slugify · live cold runs, mean recall",
            ),
            (
                "cachetools",
                "replay",
                "new_curve",
                "cachetools · new fingerprints only, replay",
            ),
        ]
    ):
        x = 70 + i % 2 * 485
        y = 140 + i // 2 * 300
        selected = {
            s: groups[p, kind, s, "cold" if kind == "live" else ""] for s in COLORS
        }
        selected = {k: v for k, v in selected.items() if v}
        limit = max(float(row["total"]) for rows in selected.values() for row in rows)
        svg.append(
            f'<text x="{x}" y="{y - 19}" font-weight="bold" font-size="16">{title}</text>'
        )
        for j in range(5):
            svg.append(
                f'<path d="M{x} {y + 50 * j}h400" stroke="#d5dfe8"/><text x="{x - 8}" y="{y + 50 * j + 5}" text-anchor="end">{100 - j * 25}%</text><text x="{x + 100 * j}" y="{y + 222}" text-anchor="middle">{limit * j / 4:.0f}</text>'
            )
        for s, rows in selected.items():
            times = sorted(t for r in rows for t in json.loads(r[key]))
            if not times:
                continue
            path = f"M{x} {y + 200}"
            for n, t in enumerate(times, 1):
                path += (
                    f"H{x + 400 * t / limit:.2f}V{y + 200 - 200 * n / len(times):.2f}"
                )
            svg.append(
                f'<path d="{path}H{x + 400}" stroke="{COLORS[s]}" stroke-width="2.4" fill="none" opacity=".9"/>'
            )
    svg.append(
        '<text x="40" y="697">Replay uses baseline intervals. Random averages 30 seeds in replay and uses seed 17 live. Curves stay at 100% after completion.</text></g></svg>'
    )
    (ROOT / "curves.svg").write_text("\n".join(svg))


def main():
    groups = defaultdict(list)
    with (DATA / "metrics.csv").open() as f:
        for r in csv.DictReader(f):
            groups[r["project"], r["kind"], r["strategy"], r["phase"]].append(r)
    lines = [
        "# Timings and ablations",
        "",
        "Seconds from harness start. Medians across repetitions or seeds. Brackets show the range for first discovery. A dash means no qualifying survivor. See metrics.csv for individual curves, known and new recall, counts and discrepancies.",
        "",
    ]
    for p in ("python-slugify", "cachetools", "inflection"):
        for kind in ("live", "replay"):
            entries = [
                (s, phase, rows)
                for (name, k, s, phase), rows in groups.items()
                if name == p and k == kind
            ]
            if not entries:
                continue
            lines.extend(
                [
                    f"## {p} · {kind}",
                    "",
                    "|Strategy|Cache|Runs|First|First new|50%|90%|95%|AUC|New AUC|Ordering|Total|",
                    "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
                ]
            )
            for s, phase, rows in entries:
                cells = [
                    s + (" (fallback)" if rows[0]["fallback"] else ""),
                    phase,
                    str(len(rows)),
                ]
                for key in METRICS:
                    value = median(rows, key)
                    formatted = "—" if value is None else f"{value:.3f}"
                    if key == "first" and value and len(rows) > 1:
                        values = [float(r[key]) for r in rows]
                        formatted += f" [{min(values):.2f}–{max(values):.2f}]"
                    cells.append(formatted)
                lines.append("|" + "|".join(cells) + "|")
            lines.append("")
    (ROOT / "tables.md").write_text("\n".join(lines))
    chart(groups)


if __name__ == "__main__":
    main()
