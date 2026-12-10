"""Capture an existing clean pytest-cov run for local agent feedback.

The stdio server only reads the resulting artifact; it never runs this command.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any

URI = "leela://coverage/status"
_REPORT_ARG = "{coverage_json}"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _local(root: Path, name: str) -> Path:
    path = root / name
    if not path.is_relative_to(root) or ".." in path.parts:
        raise ValueError("coverage path outside checkout")
    path = path.resolve(strict=True)
    if not path.is_relative_to(root):
        raise ValueError("coverage path outside checkout")
    return path


def _manifest(root: Path, roots: list[str]) -> dict[str, str]:
    files: dict[str, str] = {}
    for name in roots:
        scope = _local(root, name)
        candidates = [scope] if scope.is_file() else scope.rglob("*.py")
        for candidate in candidates:
            if not candidate.is_file():
                continue
            path = _local(root, str(candidate))
            files[path.relative_to(root).as_posix()] = _digest(path)
    return files


def _revision(root: Path) -> str:
    revision = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"],
                                       cwd=root, text=True).strip()
    if not re.fullmatch(r"[0-9a-f]{40,64}", revision):
        raise ValueError("invalid coverage revision")
    return revision


def _row(row: dict[str, Any], branches: bool) -> dict[str, Any]:
    lines = row["missing_lines"]
    arcs = row["missing_branches"] if branches else None
    if (not isinstance(lines, list)
            or any(type(line) is not int or line < 1 for line in lines)):
        raise ValueError("invalid coverage lines")
    if branches and (not isinstance(arcs, list) or any(
        not isinstance(arc, list) or len(arc) != 2
        or type(arc[0]) is not int or arc[0] < 1
        or type(arc[1]) is not int or arc[1] == 0 for arc in arcs
    )):
        raise ValueError("invalid coverage branches")
    return {"missing_lines": lines, "missing_branches": arcs}


def _gaps(root: Path, report: dict[str, Any],
          sources: dict[str, str]) -> tuple[bool, dict[str, Any]]:
    branches = report["meta"]["branch_coverage"]
    if type(branches) is not bool or not isinstance(report["files"], dict):
        raise ValueError("invalid coverage report")
    files: dict[str, Any] = {}
    for name, row in report["files"].items():
        # Ignore out-of-scope entries (e.g. dependencies or tests).
        try:
            rel = _local(root, name).relative_to(root).as_posix()
        except (OSError, ValueError):
            continue
        if rel not in sources:
            continue
        if rel in files:
            raise ValueError("duplicate coverage path")
        files[rel] = _row(row, branches)
    if not files:
        raise ValueError("no scoped coverage measurements")
    return branches, files


def _publish(root: Path, output: Path, source: list[str], watched: list[str],
             pytest_args: list[str]) -> int:
    if sum(arg.count(_REPORT_ARG) for arg in pytest_args) != 1:
        raise ValueError("supply one coverage JSON report placeholder")
    roots = sorted(set(source + watched))
    manifest = _manifest(root, roots)
    sources = _manifest(root, source)
    if not sources:
        raise ValueError("empty source scope")
    revision = _revision(root)
    # Private temporary report: do not accidentally consume old coverage.
    with TemporaryDirectory(prefix=".leela-coverage-", dir=output.parent) as tmp:
        report = Path(tmp) / "coverage.json"
        staged = Path(tmp) / "snapshot.json"
        staged.write_text("{}", encoding="utf-8")
        staged.replace(output)
        proc = subprocess.run([sys.executable, "-m", "pytest", *(
            arg.replace(_REPORT_ARG, str(report)) for arg in pytest_args
        )], cwd=root, check=False)
        if proc.returncode:
            return proc.returncode
        branches, files = _gaps(root, json.loads(report.read_bytes()), sources)
        if _revision(root) != revision or _manifest(root, roots) != manifest:
            raise ValueError("coverage source changed during tests")
        data = {
            "schema_version": 1, "checkout": str(root), "revision": revision,
            "roots": roots, "manifest": manifest,
            "branch_coverage": branches, "files": files,
            "unmeasured_files": sorted(sources.keys() - files.keys()),
        }
        staged.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        staged.replace(output)
    return 0


class CoverageStatus:
    """Read-only view of one explicitly configured coverage snapshot."""

    def __init__(self, checkout: Path, artifact: Path) -> None:
        self.checkout = checkout
        self.artifact = artifact.absolute()

    def snapshot(self, revision: str | None = None) -> dict[str, Any]:
        empty: dict[str, Any] = {"state": "unavailable", "files": {},
                                 "branch_coverage": None, "unmeasured_files": []}
        artifact_loaded = False
        try:
            if self.artifact.is_symlink():
                return empty
            data = json.loads(self.artifact.read_bytes())
            if not isinstance(data, dict) or data.get("schema_version") != 1:
                return empty
            artifact_loaded = True
            if (data["checkout"] != str(self.checkout)
                    or (revision is not None and data["revision"] != revision)
                    or _manifest(self.checkout, data["roots"]) != data["manifest"]):
                return dict(empty, state="stale")
            files = data["files"]
            branches = data["branch_coverage"]
            unmeasured = data["unmeasured_files"]
            if (not isinstance(files, dict) or not files or type(branches) is not bool
                    or not re.fullmatch(r"[0-9a-f]{40,64}", data["revision"])
                    or not isinstance(unmeasured, list)
                    or any(path not in data["manifest"] for path in (*files, *unmeasured))):
                return empty
            return {"state": "ready", "revision": data["revision"],
                    "files": {path: _row(row, branches) for path, row in files.items()},
                    "branch_coverage": branches, "unmeasured_files": unmeasured}
        except FileNotFoundError:
            return dict(empty, state="stale") if artifact_loaded else empty
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return empty


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--source", action="append", required=True,
                        help="Checkout-relative source path; repeat to add more")
    parser.add_argument("--watch", action="append", default=[],
                        help="Additional test/config paths to fingerprint")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    pytest_args = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] else args.pytest_args
    try:
        root = args.checkout.resolve(strict=True)
        result = _publish(root, args.output.absolute(), args.source, args.watch, pytest_args)
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError):
        parser.error("clean coverage report missing, changed during capture, or invalid")
    if result:
        raise SystemExit(result)


if __name__ == "__main__":
    main()
