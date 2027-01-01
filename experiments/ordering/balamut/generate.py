"""Run PyMutBench's Leela adapter on reconstructed fixed files, without executing subjects."""

import json
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from pymutbench.adapters import ad_leela
from pymutbench.generate import normalize
from pymutbench.scope import Region

from pytest_leela.order_hints import mutation_fingerprint


def generate(directory):
    start = time.monotonic()
    scope = json.loads((directory / "scope.json").read_text())
    files = json.loads((directory / "fix.json").read_text())["files"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw = root / "out"
        signatures = {}
        for name in scope:
            path = root / name
            assert path.resolve().is_relative_to(root)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(files[name]["fixed"])
        args = sys.argv
        apply = ad_leela.apply_mutation

        def observe(source, mutant):
            signatures[str(mutant.mutant_id)] = mutation_fingerprint(
                mutant, source, root
            )
            return apply(source, mutant)

        ad_leela.apply_mutation = observe
        try:
            ranges = {k: [r[:2] for r in v] for k, v in scope.items()}
            sys.argv = [
                "ad_leela",
                "--root",
                tmp,
                "--files",
                ",".join(scope),
                "--scope",
                json.dumps(ranges),
                "--out",
                str(raw),
            ]
            ad_leela.main()
        finally:
            sys.argv = args
            ad_leela.apply_mutation = apply
        arts, ledger = normalize(
            "pytest-leela",
            root,
            raw,
            {k: [Region(*r) for r in v] for k, v in scope.items()},
        )
        rows = []
        for art in arts:
            origin = art.origins[0]
            rows.append(
                [
                    origin["native_id"],
                    origin["operator"],
                    art.aid,
                    signatures[origin["native_id"]],
                ]
            )
        return {"ledger": ledger, "seconds": time.monotonic() - start, "rows": rows}


def worker(pair):
    d, out = pair
    if not out.exists():
        result = generate(d)
        out.write_text(json.dumps(result))
        print(out.stem, len(result["rows"]), round(result["seconds"], 2), flush=True)


if __name__ == "__main__":
    root, dest = map(Path, sys.argv[1:3])
    dest.mkdir(parents=True, exist_ok=True)
    pairs = [
        (d, dest / (d.parent.name + "@" + d.name + ".json"))
        for d in root.glob("*/*")
        if (d / "scope.json").exists()
    ]
    pairs.sort(key=lambda pair: (pair[0] / "fix.json").stat().st_size)
    with ProcessPoolExecutor(max_workers=3) as pool:
        list(pool.map(worker, pairs))
