"""Recheck survivors in fresh interpreters, independently of Leela's import hook."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .bench import DATA, PROJECTS, load

SLUG = """from slugify import slugify,smart_truncate
print(smart_truncate('a  b',4,True), smart_truncate('abcd',2,True), slugify('A B',replacements=[('a-b','-ok-')]),sep='|')
"""
RR = """from cachetools import LFUCache, RRCache
lfu=LFUCache(2)
lfu[2]='less frequent'
lfu[1]='more frequent'
for key in (2,1,1): lfu[key]
print(lfu.popitem())
c=RRCache(3,choice=lambda keys:keys[-1])
c.update(a=1,b=2,c=3)
del c['a']
print(c.popitem(),c.popitem())
"""
CASES = {
    "python-slugify": (
        SLUG,
        {
            4: ("len(string) <", "len(string) <="),
            10: ("return string[:max_length]", "return None"),
            15: ("next_len <", "next_len <="),
            37: ("if replacements:", "if not replacements:"),
            38: ("max_length >", "max_length >="),
        },
    ),
    "cachetools": (
        RR,
        {
            54: ("link.count + 1", "link.count // 1"),
            70: ("[-1]", "[+1]"),
            147: ("len(items) * 2", "len(items) // 2"),
        },
    ),
    "inflection": (
        "from inflection import pluralize;print(pluralize('box'))",
        {41: ("return word", "return None")},
    ),
}


def check(project, checkout):
    code, edits = CASES[project]
    _, _, rev, target, tests = PROJECTS[project]
    assert (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=checkout, text=True
        ).strip()
        == rev
    )
    run = load(project + "-pilot")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(
            ["git", "archive", rev, "-o", str(root / "source.tar")],
            cwd=checkout,
            check=True,
        )
        shutil.unpack_archive(root / "source.tar", root, filter="data")
        file = root / target
        lines = file.read_text().splitlines(keepends=True)
        env = dict(
            os.environ, PYTHONPATH=str(root / "src"), PYTHONDONTWRITEBYTECODE="1"
        )
        results = {}
        for i in [None, *edits]:
            copy = lines.copy()
            if i is not None:
                assert run["events"][i]["verdict"] in ("survived", "timeout")
                j = run["rows"][i]["line"] - 1
                old, new = edits[i]
                assert old in copy[j]
                copy[j] = copy[j].replace(old, new)
            file.write_text("".join(copy))

            def call(*args):
                return subprocess.run(
                    [sys.executable, *args],
                    cwd=root,
                    check=False,
                    env=env,
                    text=True,
                    capture_output=True,
                    timeout=180,
                )

            suite = call("-m", "pytest", "-q", tests)
            probe = call("-c", code)
            results[str(i)] = {
                "exit": suite.returncode,
                "summary": suite.stdout.splitlines()[-1],
                "witness": probe.stdout.strip(),
                "error": probe.stderr[-250:],
            }
        (DATA / (project + "-witness.txt")).write_text(
            json.dumps(results, indent=2) + "\n"
        )


if __name__ == "__main__":
    check(*sys.argv[1:])
