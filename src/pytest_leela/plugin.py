"""pytest plugin entry point for leela mutation testing."""

from __future__ import annotations

import contextlib
import fnmatch
import glob as _glob
import os
import sys
from collections.abc import Generator
from datetime import UTC, datetime
from heapq import nlargest
from pathlib import Path

import pytest

from pytest_leela.concurrency import WorkerObservation, observe_workers
from pytest_leela.config import load_config
from pytest_leela.coverage_tracker import CoveragePlugin
from pytest_leela.engine import BaselineFailure, Engine
from pytest_leela.git_diff import changed_files
from pytest_leela.models import MutantTiming, MutationProgress
from pytest_leela.mutant_events import (
    MutantEventsError,
    open_mutant_events,
    write_mutant_event,
)
from pytest_leela.operators import ALL_OPERATORS
from pytest_leela.output import format_terminal_report
from pytest_leela.resources import ResourceLimits
from pytest_leela.shard import PlanWritten, SelectionTraceWritten, Shard, ShardError, receipt_path
from pytest_leela.skill import SKILL_MARKDOWN


def _is_test_file(basename: str, python_files: list[str]) -> bool:
    """Return True if the filename matches the project's test-file patterns."""
    return basename == "conftest.py" or any(
        fnmatch.fnmatch(basename, p) for p in python_files
    )


_SKIP_DIRS = {
    ".venv",
    "venv",
    ".tox",
    "build",
    "dist",
    ".git",
    ".hg",
    "__pycache__",
    "node_modules",
    ".eggs",
    "*.egg-info",
}


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("leela", "mutation testing")
    group.addoption(
        "--skill", action="store_true", default=False,
        help="Print the bundled Leela SKILL.md and exit without collecting tests",
    )
    group.addoption(
        "--leela", action="store_true", default=False, help="Enable mutation testing"
    )
    group.addoption(
        "--leela-watch", action="store_true", default=False,
        help="Opt in to local polling mutation runs (requires one --target directory)",
    )
    group.addoption(
        "--leela-optimize-order",
        action="store_true",
        default=False,
        help=(
            "Opt in: try the cached killing test first when available, then use timing. "
            "Requires order-independent tests."
        ),
    )
    group.addoption(
        "--diff", default=None, help="Only mutate files changed since this git ref"
    )
    group.addoption(
        "--target",
        action="append",
        default=[],
        help="File/directory to mutate (repeatable)",
    )
    group.addoption("--max-cores", type=int, default=None, help="Max CPU cores")
    group.addoption("--max-memory", type=int, default=None, help="Max memory percent")
    group.addoption(
        "--leela-html",
        default=None,
        metavar="PATH",
        help="Generate interactive HTML mutation report at PATH",
    )
    group.addoption(
        "--leela-jsonl",
        default=None,
        metavar="PATH",
        help="Run mutation testing and stream completed mutants to a new JSONL file",
    )
    group.addoption("--leela-write-plan", metavar="PATH", help="Write a shared mutation plan without running mutants")
    group.addoption("--leela-selection-trace", metavar="PATH", help="Write one verified selector sidecar, without running mutants")
    group.addoption("--leela-selection-mutant", type=int, metavar="ID", help="Occurrence ID for --leela-selection-trace")
    group.addoption("--leela-verify-plan", metavar="PATH", help="Verify ordinary serial selectors against a shared plan; keep live timings")
    group.addoption("--leela-runner-evidence", metavar="PATH", help="Opt-in scoped runner evidence JSONL (exclusive creation)")
    group.addoption("--leela-shard-count", type=int, metavar="N", help="Bind a new plan to N shards")
    group.addoption("--leela-plan", metavar="PATH", help="Read a shared mutation plan for a shard")
    group.addoption("--leela-shard", metavar="INDEX/COUNT", help="Run one zero-based shard using --leela-plan")
    group.addoption(
        "--leela-benchmark",
        action="store_true",
        default=False,
        help="Run benchmark mode",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config: pytest.Config) -> int | None:
    if config.getoption("leela_watch", default=False):
        from pytest_leela.watch import pytest_main

        return pytest_main(config)
    if config.getoption("skill", default=False):
        print(SKILL_MARKDOWN, end="")
        return pytest.ExitCode.OK
    return None


def _shard_options(config: pytest.Config) -> Shard | None:
    write, read, part = (config.getoption(k, default=None) for k in (
        "leela_write_plan", "leela_plan", "leela_shard"
    ))
    verify = config.getoption("leela_verify_plan", default=None)
    count_for_plan = config.getoption("leela_shard_count", default=None)
    trace = config.getoption("leela_selection_trace", default=None)
    mutant = config.getoption("leela_selection_mutant", default=None)
    tracing = trace is not None or mutant is not None
    if tracing and (trace is None or mutant is None or mutant < 0 or read is None or part is None or write is not None or config.getoption("leela_jsonl", default=None) is not None):
        raise pytest.UsageError("selection trace needs --leela-plan, --leela-shard, --leela-selection-trace and nonnegative --leela-selection-mutant, without JSONL or plan writing")
    if write is None and read is None and part is None and count_for_plan is None and verify is None:
        return None
    if any(config.getoption(k, default=None) for k in (
        "skill", "diff", "leela_optimize_order", "leela_benchmark", "leela_html",
        "collectonly", "setuponly", "setupplan", "numprocesses",
    )) or config.getoption("dist", default="no") != "no":
        raise pytest.UsageError("Leela sharding needs a serial ordinary run without diff, optimize-order, benchmark or HTML")
    if verify is not None:
        if any(v is not None for v in (write, read, part, count_for_plan)) or tracing:
            raise pytest.UsageError("--leela-verify-plan cannot be combined with shard options")
        if config.getoption("leela_jsonl", default=None) is None:
            raise pytest.UsageError("--leela-verify-plan requires --leela-jsonl")
        from pytest_leela.shard import _load_plan
        try:
            count = _load_plan(Path(verify)).count
        except ShardError as exc:
            raise pytest.UsageError(str(exc)) from exc
        return Shard(Path(verify), config.rootpath.resolve(), count=count,
                     config_path=config.inipath, serial=True)
    if write is not None and read is None and part is None and count_for_plan is not None and count_for_plan > 0:
        if config.getoption("leela_jsonl", default=None) is not None:
            raise pytest.UsageError("--leela-write-plan does not emit mutant events")
        return Shard(Path(write), config.rootpath.resolve(), count=count_for_plan, write=True, config_path=config.inipath)
    if write is None and read is not None and part is not None and count_for_plan is None:
        try:
            index, count = map(int, part.split("/"))
        except ValueError:
            pass
        else:
            if 0 <= index < count:
                if config.getoption("leela_jsonl", default=None) is None and not tracing:
                    raise pytest.UsageError("--leela-shard requires a fresh --leela-jsonl PATH")
                return Shard(Path(read), config.rootpath.resolve(), index, count, config_path=config.inipath,
                             trace_path=Path(trace) if trace is not None else None, trace_mutant=mutant)
    raise pytest.UsageError("use --leela-write-plan PATH --leela-shard-count N or --leela-plan PATH --leela-shard INDEX/COUNT (zero-based)")


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("leela_watch", default=False):
        return
    shard = _shard_options(config)
    if (
        shard is not None
        or config.getoption("leela", default=False)
        or config.getoption("leela_html", default=None)
        or config.getoption("leela_jsonl", default=None) is not None
    ):
        config.pluginmanager.register(LeelaPlugin(config, shard), "leela-plugin")
    elif config.getoption("leela_benchmark", default=False):
        from pytest_leela.benchmark import BenchmarkPlugin

        config.pluginmanager.register(BenchmarkPlugin(config), "leela-benchmark")


def _find_target_files(target: str, python_files: list[str]) -> list[str]:
    """Resolve a --target path to a list of .py files."""
    target_path = os.path.abspath(target)
    if os.path.isfile(target_path) and target_path.endswith(".py"):
        return [target_path]
    if os.path.isdir(target_path):
        return sorted(
            os.path.abspath(p)
            for p in _glob.glob(os.path.join(target_path, "**", "*.py"), recursive=True)
            if not os.path.basename(p).startswith("__")
            and not _is_test_file(os.path.basename(p), python_files)
        )
    return []


def _find_default_targets(rootpath: Path, python_files: list[str]) -> list[str]:
    """Look for common source directories to use as default targets.

    Falls back to rootpath itself when no ``src/`` or ``target/`` directory
    exists, so that projects with a flat layout still get mutation coverage.
    """
    for candidate in ("target", "src"):
        candidate_dir = rootpath / candidate
        if candidate_dir.is_dir():
            return sorted(
                os.path.abspath(str(p))
                for p in candidate_dir.rglob("*.py")
                if not p.name.startswith("__")
                and not _is_test_file(p.name, python_files)
            )
    # Fallback: scan rootpath itself for a flat-layout project
    return sorted(
        os.path.abspath(str(p))
        for p in rootpath.rglob("*.py")
        if not p.name.startswith("__")
        and not _is_test_file(p.name, python_files)
        and not any(
            part in _SKIP_DIRS or fnmatch.fnmatch(part, "*.egg-info")
            for part in p.relative_to(rootpath).parts
        )
    )


def _apply_excludes(
    files: list[str], excludes: tuple[str, ...] | list[str], rootpath: Path
) -> list[str]:
    """Filter out files matching any of the exclude glob patterns.

    Each file path is made relative to *rootpath* before matching against
    patterns with :func:`fnmatch.fnmatch`.
    """
    if not excludes:
        return files
    root = str(rootpath)
    result: list[str] = []
    for filepath in files:
        rel = os.path.relpath(filepath, root).replace(os.sep, "/")
        if not any(fnmatch.fnmatch(rel, pat) for pat in excludes):
            result.append(filepath)
    return result


class LeelaPlugin:
    def __init__(self, config: pytest.Config, shard: Shard | None = None) -> None:
        self.config = config
        self._shard = shard
        self._coverage_plugin: CoveragePlugin | None = None

    def pytest_sessionstart(self, session: pytest.Session) -> None:
        """Resolve target files early and install coverage tracing.

        By tracing coverage during the normal test run (instead of
        re-running all tests in Engine.run), we eliminate one full test
        suite execution from the mutation testing pipeline.
        """
        target_files = self._resolve_target_files(session)
        if target_files:
            self._coverage_plugin = CoveragePlugin(set(target_files))
            session.config.pluginmanager.register(
                self._coverage_plugin, "leela-coverage"
            )

    def _resolve_target_files(self, session: pytest.Session) -> list[str]:
        """Resolve target files from config options."""
        rootpath = session.config.rootpath
        leela_config = load_config(rootpath)
        python_files = self.config.getini("python_files")

        targets = self.config.getoption("target", default=[])
        diff_base = self.config.getoption("diff", default=None)

        if targets:
            target_files: list[str] = []
            for t in targets:
                target_files.extend(_find_target_files(t, python_files))
            target_files = sorted(set(target_files))
        elif diff_base:
            target_files = changed_files(diff_base, test_file_patterns=python_files)
        else:
            target_files = _find_default_targets(rootpath, python_files)

        return _apply_excludes(target_files, leela_config.exclude, rootpath)

    @contextlib.contextmanager
    def _outer_django_db_unblocked(self) -> Generator[None]:
        """Lift the outer session's pytest-django DB block for leela's run.

        pytest-django blocks DB access at configure time and only restores it
        at unconfigure, so it is still blocked here.  Each inner session's
        ``DjangoDbBlocker`` records whatever ``ensure_connection`` is on
        first use as the "real" one (pytest_django/plugin.py,
        ``_dj_db_wrapper``: "self._real_ensure_connection =
        BaseDatabaseWrapper.ensure_connection"), so it would record the
        outer block and its ``unblock()`` could never reach the database.
        """
        if "pytest_django.plugin" not in sys.modules:
            # pytest-django is not installed or not loaded: nothing to lift.
            yield
            return
        from pytest_django.plugin import blocking_manager_key

        if blocking_manager_key not in self.config.stash:
            # Loaded but disabled for this session (``-p no:django``).
            yield
            return
        with self.config.stash[blocking_manager_key].unblock():
            yield

    def _concurrency_summary(
        self, mutant_ran: bool, max_cores: int | None,
        workers_observed: WorkerObservation | None = None,
    ) -> str:
        # The current Engine calls the mutant runner synchronously. A completed
        # call therefore establishes a peak of one, regardless of CPU settings.
        peak = "1 (serial)" if mutant_ran else "0 (no mutants executed)"
        outer_workers = self.config.getoption("numprocesses", default=None)
        cores = "unset" if max_cores is None else str(max_cores)
        workers = "unset" if outer_workers is None else str(outer_workers)
        worker_peak = (
            workers_observed.summary() if workers_observed is not None
            else "unknown (no observation)" if mutant_ran
            else "0 (no pytest workers observed)"
        )
        dispatch = (
            "serial pytest.main() calls with fresh Django interpreters"
            if workers_observed is not None and workers_observed.isolated
            else "serial calls to in-process pytest.main()"
        )
        return (
            f"Leela mutant concurrency (observed peak): {peak}\n"
            f"Mutation test dispatch model: {dispatch}\n"
            f"Pytest worker concurrency during mutation (observed peak): {worker_peak}\n"
            f"Configured only: --max-cores={cores}; outer pytest -n={workers}"
        )

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        if exitstatus != 0:
            return

        rootpath = session.config.rootpath
        leela_config = load_config(rootpath)

        # Resolve operator categories
        enabled_categories = leela_config.operators
        if "all" in enabled_categories:
            enabled_categories = ALL_OPERATORS

        diff_base = self.config.getoption("diff", default=None)

        # Reuse target files resolved during pytest_sessionstart
        target_files = self._resolve_target_files(session)
        events_path = self.config.getoption("leela_jsonl", default=None)
        # Retrieve coverage map collected during the normal test run
        # (avoids re-running the entire test suite).
        pre_coverage_map = None
        if self._coverage_plugin is not None:
            pre_coverage_map = self._coverage_plugin.coverage_map
            pre_coverage_map.test_times = self._coverage_plugin.test_times

        # Collect test node IDs from the session instead of hardcoding a
        # ``tests/`` directory.  This lets pytest-leela work with any test
        # layout (Django apps, flat repos, monorepos, etc.).
        test_node_ids = [item.nodeid for item in session.items]

        limits = ResourceLimits(
            max_cores=self.config.getoption("max_cores", default=None),
            max_memory_percent=self.config.getoption("max_memory", default=None),
        )

        tw = (
            session.config.get_terminal_writer()
            if hasattr(session.config, "get_terminal_writer")
            and session.config.pluginmanager.hasplugin("terminalreporter")
            else None
        )

        def write_terminal_report(report: str) -> None:
            if tw:
                tw.write(report)
            else:
                print(report)

        optimize_order = self.config.getoption("leela_optimize_order", default=False)
        ordering = (
            "Mutation test order: optimized (cached killer first when available, then timing; "
            "requires order-independent tests)"
            if optimize_order
            else "Mutation test order: standard (optimization off; enable with --leela-optimize-order)"
        )
        zero_concurrency = f"\n{self._concurrency_summary(False, limits.max_cores)}\n{ordering}\n"

        if not target_files and events_path is None and self._shard is None:
            write_terminal_report(zero_concurrency)
            return

        # Bind the outer output before inner pytest sessions replace sys.stdout.
        stream = sys.stdout

        def write_progress(message: str, *, leading_newline: bool = False) -> None:
            timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            prefix = "\n" if leading_newline else ""
            line = f"{prefix}leela: {timestamp} {message}\n"
            if tw is not None:
                tw.write(line, flush=True)
            else:
                stream.write(line)
                stream.flush()

        def report_progress(progress: MutationProgress) -> None:
            counts = (
                f"{progress.completed}/{progress.runnable} runnable mutants completed"
                f"; {progress.pruned} pruned"
            )
            if progress.active is not None:
                point = progress.active.point
                detail = (
                    f"testing mutant {progress.completed + 1}/{progress.runnable} "
                    f"{point.module_name}:{point.lineno}:{point.col_offset} "
                    f"{point.original_op} -> {progress.active.replacement_op}"
                )
            else:
                detail = {
                    "baseline": "checking baseline",
                    "memory limit": "stopped at memory limit",
                    "done": "finished",
                }[progress.phase]
            write_progress(f"{detail} ({counts})")

        timings: list[MutantTiming] = []

        def timing_detail(timing: MutantTiming) -> str:
            mutant = timing.mutant
            point = mutant.point
            return (
                f"id={mutant.mutant_id} {point.file_path!r}:{point.lineno}:{point.col_offset} "
                f"{point.original_op} -> {mutant.replacement_op}: {'timeout' if timing.timed_out else timing.status} "
                f"({timing.wall_time_seconds:.3f}s wall time)"
            )

        def report_timing(timing: MutantTiming) -> None:
            timings.append(timing)
            write_progress(f"completed mutant {timing_detail(timing)}")
            if timing.error is not None:
                # repr keeps multiline diagnostics on one flushed, ID-tagged line.
                write_progress(
                    f"mutant error id={timing.mutant.mutant_id}: {timing.error!r}"
                )
            if events is not None:
                write_mutant_event(events, timing)

        try:
            if self._shard is not None and not self._shard.write and self._shard.trace_path is None:
                assert events_path is not None
                if os.path.lexists(receipt_path(Path(events_path))):
                    raise ShardError("shard completion receipt already exists")
            from pytest_leela.runner_evidence import evidence_stream

            with open_mutant_events(events_path) as events, evidence_stream(
                self.config.getoption("leela_runner_evidence", default=None)
            ):
                if not target_files:
                    if self._shard is not None:
                        raise ShardError("no mutation targets")
                    write_terminal_report(zero_concurrency)
                    return
                html_path = self.config.getoption("leela_html", default=None)
                engine = Engine(enabled_categories=enabled_categories)
                order_hints = None
                cache = getattr(self.config, "cache", None)
                if optimize_order and cache is not None:
                    from pytest_leela.order_hints import OrderHints

                    try:
                        hint_path = cache.mkdir("leela") / "order-v2.json"
                        order_hints = OrderHints(hint_path, self.config.rootpath)
                    except OSError:
                        pass
                write_progress("finding runnable mutants", leading_newline=True)
                with self._outer_django_db_unblocked(), observe_workers() as workers_observed:
                    result = engine.run(
                        target_files,
                        test_node_ids=test_node_ids,
                        limits=limits,
                        diff_base=diff_base,
                        pre_coverage_map=pre_coverage_map,
                        on_progress=report_progress,
                        on_mutant_timing=report_timing,
                        optimize_order=optimize_order,
                        order_hints=order_hints,
                        shard=self._shard,
                    )
                if events is not None and html_path is not None:
                    from pytest_leela.html_report import generate_html_report

                    generate_html_report(result, html_path, jsonl_fd=events.fileno(), ordering=ordering)
        except SelectionTraceWritten:
            write_terminal_report("\nLeela: verified selection trace written; no mutants executed\n")
            return
        except PlanWritten:
            write_terminal_report("\nLeela: shared mutation plan written\n")
            return
        except (BaselineFailure, MutantEventsError, ShardError) as exc:
            message = f"\nleela: aborted: {exc}\n"
            if tw:
                tw.write(message)
            else:
                print(message)
            session.exitstatus = 1
            return

        if timings:
            write_progress("slowest mutants by wall time (up to 5):")
            for timing in nlargest(5, timings, key=lambda timing: timing.wall_time_seconds):
                write_progress(f"  {timing_detail(timing)}")

        report = format_terminal_report(result)
        report += f"\n{self._concurrency_summary(bool(timings), limits.max_cores, workers_observed)}\n{ordering}\n"

        write_terminal_report(report)

        if html_path is not None and events_path is None:
            from pytest_leela.html_report import generate_html_report

            generate_html_report(result, html_path, ordering=ordering)

        if result.survived or (result.errors and leela_config.fail_on_error):
            session.exitstatus = 1
        if self._shard is not None:
            assert events_path is not None
            try:
                self._shard.complete(Path(events_path))
            except ShardError as exc:
                write_terminal_report(f"\nleela: aborted: {exc}\n")
                session.exitstatus = 1
