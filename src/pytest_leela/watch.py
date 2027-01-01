"""Opt-in local polling around the existing Leela diff run."""

from __future__ import annotations

import argparse
import fcntl
from fnmatch import fnmatch
import hashlib
import json
import math
import os
import signal
import shlex
import stat
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import pytest


def _git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=root)


def _commit(root: Path, ref: str) -> str:
    return _git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()


def _snapshot(root: Path, base: str) -> tuple[str, str, dict[str, bytes]]:
    paths = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    files: dict[str, bytes] = {}
    for name in paths.split(b"\0"):
        if not name:
            continue
        path = root / os.fsdecode(name)
        if path.suffix not in {".py", ".toml", ".ini", ".cfg"} or not path.resolve().is_relative_to(root):
            continue
        try:
            if path.is_file():
                files[os.fsdecode(name)] = hashlib.sha256(path.read_bytes()).digest()
        except FileNotFoundError:
            # An atomic save or rename can finish between is_file and read.
            continue
    return _commit(root, "HEAD"), _commit(root, base), files


def _mode(root: Path, base: str, source: Path, changed: set[str]) -> str:
    """Only use diff mode when every relevant input maps to a tracked source diff."""
    changed_in_git: set[bytes] = set()
    for ref in (base, f"{base}...HEAD"):
        changed_in_git.update(_git(root, "diff", "--name-only", "-z", ref).split(b"\0"))
    changed_in_git.update(
        name for name in _git(root, "ls-files", "-z", "--others", "--exclude-standard").split(b"\0")
        if Path(os.fsdecode(name)).suffix in {".py", ".toml", ".ini", ".cfg"}
    )
    changed_in_git.discard(b"")
    eligible = set(_git(root, "diff", "--name-only", "-z", "--diff-filter=ACMR", base).split(b"\0"))
    for name in changed | {os.fsdecode(path) for path in changed_in_git}:
        path = Path(name)
        if (
            path.suffix != ".py" or not path.is_relative_to(source)
            or path.name == "conftest.py"
            or any(fnmatch(path.name, pattern) for pattern in ("test_*.py", "*_test.py", "describe_*.py"))
            or os.fsencode(name) not in eligible
        ):
            return "full"
    return "diff" if changed else "full"


def _stop(process: subprocess.Popen[bytes]) -> None:
    """Kill only this invocation's process group, including test workers."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=2)


def _status(state: str, **fields: object) -> None:
    print(json.dumps({"watch": state, **fields}), flush=True)


def _seconds(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("must be a finite number greater than zero")
    return value


def _private_directory(path: Path) -> None:
    """Reject redirected/shared artifact storage before starting project code."""
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("watch results must be a private, owned directory (not a symlink)")


def _lock(path: Path) -> int:
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_nlink != 1):
        os.close(fd)
        raise ValueError("watch lock must be a private, owned regular file")
    return fd


def pytest_main(config: pytest.Config) -> int:
    """Use pytest's parsed opt-in, but never let a child inherit activation."""
    targets = config.getoption("target")
    if len(targets) != 1:
        raise pytest.UsageError("--leela-watch requires exactly one --target source directory")
    incompatible = (
        "skill", "diff", "leela_jsonl", "leela_html", "leela_benchmark",
        "leela_write_plan", "leela_plan", "leela_shard", "leela_shard_count",
        "leela_selection_trace", "leela_selection_mutant", "collectonly",
        "setuponly", "setupplan", "numprocesses",
    )
    if any(config.getoption(key, default=None) is not None
           and config.getoption(key, default=None) is not False for key in incompatible):
        raise pytest.UsageError("--leela-watch needs a serial ordinary run without diff, reports or plans")
    if config.getoption("dist", default="no") != "no":
        raise pytest.UsageError("--leela-watch needs a serial ordinary run")
    # Flatten config/environment addopts once, then disable implicit addopts in
    # the child. Keep normal pytest flags, paths and cache_dir unchanged.
    raw = [*config.getini("addopts"), *shlex.split(os.environ.get("PYTEST_ADDOPTS", "")),
           *config.invocation_params.args]
    child_args: list[str] = []
    skip = False
    for token in raw:
        if skip:
            skip = False
            continue
        if token == "--target":
            skip = True
        elif token != "--leela-watch" and not token.startswith("--target="):
            child_args.append(token)
    source = (Path.cwd() / targets[0]).resolve()
    return main(["--source", str(source)], pytest_args=child_args)


def main(argv: list[str] | None = None, *, pytest_args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Source directory relative to the repository root")
    parser.add_argument("--base", default="HEAD", help="Git comparison ref (default: HEAD)")
    parser.add_argument("--interval", type=_seconds, default=0.5, help="Polling interval in seconds")
    parser.add_argument("--debounce", type=_seconds, default=0.75, help="Quiet period in seconds")
    parser.add_argument("--leela-optimize-order", action="store_true", help="Use normal advisory test-order hints")
    args = parser.parse_args(argv)
    child_args = list(pytest_args or [])
    if args.leela_optimize_order:
        child_args.append("--leela-optimize-order")
    child_env = dict(os.environ)
    child_env.pop("PYTEST_ADDOPTS", None)
    try:
        root = Path(os.fsdecode(_git(Path.cwd(), "rev-parse", "--show-toplevel").rstrip(b"\n")))
        source = (root / args.source).resolve().relative_to(root)
        if source == Path(".") or not (root / source).is_dir():
            parser.error("--source must be a source subdirectory of the checkout")
        # Keep local artifacts outside the working-tree scan.
        git_dir = Path(os.fsdecode(_git(root, "rev-parse", "--absolute-git-dir").rstrip(b"\n")))
        results = git_dir / "leela-watch"
        _private_directory(results)
        with os.fdopen(_lock(results / "lock"), "a") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                _status("unknown", error="a watcher already owns this checkout")
                return 2
            last = None
            pending = None
            changed = time.monotonic()
            while True:
                current = _snapshot(root, args.base)
                if current != pending:
                    pending = current
                    changed = time.monotonic()
                if current != last and time.monotonic() - changed >= args.debounce:
                    revision, base, files = current
                    previous: dict[str, bytes] = last[2] if last else {}
                    edited = {name for name in files.keys() | previous.keys() if files.get(name) != previous.get(name)}
                    mode = _mode(root, base, source, edited) if last and last[:2] == current[:2] else "full"
                    scope = ["--diff", base] if mode == "diff" else []
                    run_id = uuid4().hex
                    events = results / f"{run_id}.jsonl"
                    reason = "tracked-source-diff" if mode == "diff" else "full-target-fallback"
                    _status("running", run_id=run_id, revision=revision, base=base, scope=mode,
                            selection_reason=reason)
                    stale = False
                    with subprocess.Popen(
                        [
                            sys.executable, "-m", "pytest", *child_args, "-o", "addopts=",
                            "--leela", "--target", str(root / source),
                            "--leela-jsonl", str(events), *scope,
                        ],
                        cwd=root if pytest_args is None else Path.cwd(),
                        env=child_env,
                        stdout=sys.stderr,
                        start_new_session=True,
                    ) as process:
                        try:
                            while process.poll() is None:
                                time.sleep(args.interval)
                                if _snapshot(root, args.base) != current:
                                    stale = True
                                    _stop(process)
                                    break
                        except BaseException:
                            _stop(process)
                            events.unlink(missing_ok=True)
                            raise
                    stale = stale or _snapshot(root, args.base) != current
                    if stale:
                        events.unlink(missing_ok=True)
                        _status("superseded", run_id=run_id, revision=revision, exit_code=process.returncode)
                    else:
                        _status(
                            "process-exited",
                            run_id=run_id,
                            revision=revision,
                            scope=mode,
                            selection_reason=reason,
                            exit_code=process.returncode,
                            events=str(events) if events.is_file() else None,
                        )
                    last = None if stale else current
                    if stale:
                        pending = None
                time.sleep(args.interval)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        _status("unknown", error=str(error))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
