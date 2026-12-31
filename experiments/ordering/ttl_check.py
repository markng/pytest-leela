"""Probe two covering tests against the same materialized TTLCache edits."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .bench import DATA, PROJECTS, load

TESTS = [
    "tests.test_func.TTLDecoratorTest.test_decorator_needs_rlock",
    "tests.test_ttl.TTLCacheTest.test_ttl",
]
EDITS = {
    93: ("not (", "("),
    95: (" < ", " >= "),
    96: ("if expired:", "if not expired:"),
    99: ("time + self.__ttl", "time - self.__ttl"),
}


def main(checkout):
    _, _, rev, target, _ = PROJECTS["cachetools"]
    rows = load("cachetools-pilot")["rows"]
    results = []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "repo"
        subprocess.run(["git", "clone", "-q", "--local", checkout, root], check=True)
        subprocess.run(["git", "checkout", "-q", rev], cwd=root, check=True)
        path = root / target
        source = path.read_text().splitlines(True)
        for i in [None, *EDITS]:
            lines = source.copy()
            if i is not None:
                j = rows[i]["line"] - 1
                old, new = EDITS[i]
                assert old in lines[j]
                lines[j] = lines[j].replace(old, new)
            path.write_text("".join(lines))
            for test in TESTS:
                script = "import faulthandler,unittest; faulthandler.dump_traceback_later(2); unittest.main(module=None)"
                try:
                    run = subprocess.run(
                        [sys.executable, "-B", "-c", script, test],
                        cwd=root,
                        env=dict(
                            os.environ, PYTHONPATH=str(root / "src"), PYTHONHASHSEED="0"
                        ),
                        capture_output=True,
                        timeout=5,
                        check=False,
                    )
                    status = run.returncode
                    err = run.stderr
                except subprocess.TimeoutExpired as exc:
                    status = "timeout"
                    err = exc.stderr or b""
                results.append(
                    {
                        "index": i,
                        "test": test,
                        "status": status,
                        "trace": err.decode().replace(str(root), ".")[:1800],
                    }
                )
    assert all(r["status"] == 0 for r in results[:2])
    (DATA / "ttl-check.txt").write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
