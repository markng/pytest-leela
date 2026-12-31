"""Recreate pinned fixtures, capture serial cold/warm pairs, retain raw traces."""

import gzip
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .rank import labelled

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).parent / "data"
PROJECTS = {
    "python-slugify": (
        "un33k/python-slugify",
        "58031becacdc8945393ddf628e84a6785cd08066",
        "f85f9488520148d5f6899b5639199882b605e30a",
        "slugify/slugify.py",
        "test.py",
    ),
    "inflection": (
        "jpvanhal/inflection",
        "b00d4d348b32ef5823221b20ee4cbd1d2d924462",
        "1d1699df2a988bc3038326d1663ee2510df33a69",
        "inflection/__init__.py",
        "test_inflection.py",
    ),
    "cachetools": (
        "tkem/cachetools",
        "e497575fcb4d29dfb773824956539215db964059",
        "4a238adc490e81db58d843b011afdbe3dd9097a5",
        "src/cachetools/__init__.py",
        "tests",
    ),
    "config": (
        "markng/pytest-leela",
        None,
        "0b0f079fd5a002d6d4ac1a91a9f2a909eaf6d9b1",
        "src/pytest_leela/config.py",
        "tests/leela/describe_config.py",
    ),
    "self": (
        "markng/pytest-leela",
        None,
        "0b0f079fd5a002d6d4ac1a91a9f2a909eaf6d9b1",
        "src/pytest_leela/resources.py",
        "tests/leela/describe_resources.py",
    ),
}


def save(name, d):
    (DATA / (name + ".json.gz")).write_bytes(
        gzip.compress(json.dumps(d, separators=(",", ":")).encode(), mtime=0)
    )


def load(name):
    return json.loads(gzip.decompress((DATA / (name + ".json.gz")).read_bytes()))


def capture(project, mode, strategies):
    if mode not in ("validate", "once", "pilot", "history"):
        raise ValueError(mode)
    repo, old, current, target, tests = PROJECTS[project]
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp) / "src"
        subprocess.run(
            ["git", "clone", "-q", "https://github.com/" + repo + ".git", work],
            check=True,
        )
        subprocess.run(
            ["git", "checkout", "-q", old if mode == "history" else current],
            cwd=work,
            check=True,
        )
        history = Path(temp) / "labels"
        history.write_text(
            json.dumps(
                labelled(load(project + "-history"))
                if old and mode != "history"
                else []
            )
        )
        offset = int(os.environ.get("ORDER_REPEAT_OFFSET", "0"))
        for repeat in range(offset, offset + (2 if mode == "validate" else 1)):
            for strategy in strategies[::-1] if repeat % 2 else strategies:
                cache = Path(temp) / f"cache-{repeat}-{strategy}"
                for phase in ["cold", "warm"] if mode == "validate" else ["cold"]:
                    name = (
                        project
                        + "-"
                        + (
                            f"{strategy}-{repeat}-{phase}"
                            if mode in ("validate", "once")
                            else mode
                        )
                    )
                    print(name, flush=True)
                    out = Path(temp) / name
                    env = dict(
                        os.environ,
                        PYTHONHASHSEED="0",
                        PYTHONPATH=os.pathsep.join(
                            map(str, [ROOT, ROOT / "src", work / "src", work])
                        ),
                    )
                    cmd = [
                        sys.executable,
                        "-m",
                        "experiments.ordering.capture",
                        str(out),
                        strategy,
                        str(history),
                        "-q",
                        "-o",
                        f"cache_dir={cache}",
                        "--leela",
                        "--leela-optimize-order",
                        "--target",
                        target,
                        tests,
                    ]
                    result = subprocess.run(
                        cmd,
                        cwd=work,
                        check=False,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                    )
                    if result.returncode not in (0, 1) or not out.exists():
                        raise RuntimeError(result.stdout.decode()[-3000:])
                    run = json.loads(out.read_text())
                    assert run["meta"]["exit"] == int(
                        any(e["verdict"] == "survived" for e in run["events"])
                    )
                    save(name, run)


if __name__ == "__main__":
    capture(sys.argv[1], sys.argv[2], sys.argv[3:] or ["baseline"])
