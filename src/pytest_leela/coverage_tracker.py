"""Per-test line coverage via sys.settrace."""

from __future__ import annotations

import contextlib
import functools
import io
import os
import sys
import threading
import time
import types
from typing import Any

import pytest

from pytest_leela.models import CoverageMap


class _LineTracer:
    """Trace function that records line execution for target files."""

    def __init__(self, target_files: set[str]) -> None:
        self.target_files = target_files
        self.lines_hit: set[tuple[str, int]] = set()
        self._active = False

    def start(self) -> None:
        self.lines_hit.clear()
        self._active = True
        sys.settrace(self._trace)
        threading.settrace(self._trace)

    def stop(self) -> set[tuple[str, int]]:
        sys.settrace(None)
        threading.settrace(None)
        self._active = False
        return self.lines_hit.copy()

    def _trace(self, frame: Any, event: str, arg: Any) -> Any:
        if not self._active:
            return None
        if event == "call":
            filename = frame.f_code.co_filename
            if filename in self.target_files:
                return self._trace_lines
            return None
        return None

    def _trace_lines(self, frame: Any, event: str, arg: Any) -> Any:
        if event == "line":
            filename = frame.f_code.co_filename
            if filename in self.target_files:
                self.lines_hit.add((filename, frame.f_lineno))
        return self._trace_lines


class CoveragePlugin:
    """pytest plugin that collects per-test coverage."""

    def __init__(self, target_files: set[str]) -> None:
        self.target_files = {os.path.abspath(f) for f in target_files}
        self.tracer = _LineTracer(self.target_files)
        self.coverage_map = CoverageMap()
        self.test_times: dict[str, float] = {}
        self._test_start: float = 0.0
        self._cache_hits: dict[Any, int] = {}

    def _target_caches(self) -> dict[Any, types.FunctionType]:
        """Find module-global stdlib caches of target functions, without calling users.

        Cache hits have no Python frame, so line tracing alone cannot observe
        these dependencies. Only inspect real module dictionaries and the
        stdlib wrapper type; never invoke arbitrary cache protocols or clear
        application caches. Aliases are deduplicated by wrapper identity.
        """
        caches = {}
        # Resolve the builtin descriptor once per scan, not once per loaded
        # module. Calling this bound descriptor still bypasses user hooks.
        module_namespace = vars(types.ModuleType)["__dict__"].__get__
        for module in list(sys.modules.values()):
            if not issubclass(type(module), types.ModuleType):
                continue
            # The base descriptor bypasses LazyLoader and user attribute hooks,
            # including a module subclass's __dict__ property.
            namespace = module_namespace(module)
            if namespace.get("__file__") not in self.target_files:
                continue
            for value in list(namespace.values()):
                if not issubclass(type(value), functools._lru_cache_wrapper):
                    continue
                wrapped = vars(value).get("__wrapped__")
                if (issubclass(type(wrapped), types.FunctionType)
                        and wrapped.__code__.co_filename in self.target_files):
                    caches[value] = wrapped
        return caches

    def pytest_runtest_setup(self, item: pytest.Item) -> None:
        self._test_start = time.monotonic()
        self._cache_hits = {
            cache: functools._lru_cache_wrapper.cache_info(cache).hits
            for cache in self._target_caches()
        }
        self.tracer.start()

    def pytest_runtest_teardown(
        self, item: pytest.Item, nextitem: pytest.Item | None
    ) -> None:
        lines = self.tracer.stop()
        # Attribute an observed cache hit to its wrapped body, not to unrelated
        # functions in the file. New imports start at zero hits. This augments
        # coverage only; the cache and its counters are left untouched.
        for cache, wrapped in self._target_caches().items():
            hits = functools._lru_cache_wrapper.cache_info(cache).hits
            if hits > self._cache_hits.get(cache, 0):
                code = wrapped.__code__
                lines.update(
                    (code.co_filename, line)
                    for _, _, line in code.co_lines() if line is not None
                )
        self._cache_hits.clear()
        test_id = item.nodeid
        self.test_times[test_id] = time.monotonic() - self._test_start
        for file_path, lineno in lines:
            self.coverage_map.add(file_path, lineno, test_id)


def collect_coverage(
    target_files: list[str],
    test_dir: str | None = None,
    extra_args: list[str] | None = None,
    test_node_ids: list[str] | None = None,
) -> CoverageMap:
    """Run all tests once, collecting per-test line coverage."""
    plugin = CoveragePlugin(set(target_files))

    args = [
        "--tb=no",
        "-q",
        "--no-header",
        "--override-ini=addopts=",
        "-p",
        "no:leela",
        "-p",
        "no:leela-benchmark",
        "--capture=sys",
    ]

    if test_node_ids:
        args.extend(test_node_ids)
    elif test_dir:
        args.append(test_dir)

    if extra_args:
        args.extend(extra_args)

    # Run pytest with our coverage plugin (suppress noisy output)
    with (
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        pytest.main(args, plugins=[plugin])

    plugin.coverage_map.test_times = plugin.test_times
    return plugin.coverage_map
