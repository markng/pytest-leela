"""Terminal-only observations of supported serial mutation pytest dispatch.

A worker means an in-process session entering a test protocol, not a CPU,
thread, or subprocess used by the test itself. Configuration is not evidence.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import pytest


class WorkerObservation:
    def __init__(self) -> None:
        self.peak = 0
        self.unknown = False

    def summary(self) -> str:
        if self.unknown:
            return "unknown (unsupported plugin or nested pytest execution)"
        if self.peak:
            return "1 (verified serial in-process worker)"
        return "0 (no pytest workers observed)"


_current: ContextVar[WorkerObservation | None] = ContextVar("leela_workers", default=None)


@contextmanager
def observe_workers() -> Generator[WorkerObservation]:
    observation = WorkerObservation()
    token = _current.set(observation)
    try:
        yield observation
    finally:
        _current.reset(token)


class _SerialWorkerProbe:
    def __init__(self, observation: WorkerObservation) -> None:
        self.observation = observation

    def _check_dispatch(self, config: Any) -> None:
        # Inspect after conftests and collection-time plugins have loaded.
        # Third-party runtest hooks can replace dispatch or nest pytest.
        for name in dir(config.hook):
            if not name.startswith("pytest_runtest"):
                continue
            for impl in getattr(config.hook, name).get_hookimpls():
                module = getattr(impl.function, "__module__", "")
                if impl.plugin is self or module.startswith(("_pytest.", "pytest_leela.")):
                    continue
                self.observation.unknown = True
        if hasattr(config, "workerinput") or config.getoption("numprocesses", default=None):
            self.observation.unknown = True

    def pytest_sessionstart(self, session: Any) -> None:
        self._check_dispatch(session.config)

    def pytest_sessionfinish(self, session: Any) -> None:
        # A replacing runtestloop may never enter the protocol at all.
        self._check_dispatch(session.config)

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: Any, nextitem: Any) -> Generator[None, Any, None]:
        self._check_dispatch(item.config)
        self.observation.peak = 1
        yield


@contextmanager
def observe_inner_pytest(enabled: bool, plugins: list[Any]) -> Generator[None]:
    """Observe mutation attempts without changing pytest arguments or results.

    Forward nested pytest.main calls unchanged, but invalidate the serial claim.
    Nested/plugin-managed workers are deliberately not measured.
    """
    observation = _current.get()
    if observation is None or not enabled:
        yield
        return
    plugins.append(_SerialWorkerProbe(observation))
    original = pytest.main
    active = False

    def observed_main(*args: Any, **kwargs: Any) -> Any:
        nonlocal active
        if active:
            observation.unknown = True
            return original(*args, **kwargs)
        active = True
        try:
            return original(*args, **kwargs)
        finally:
            active = False

    pytest.main = observed_main
    try:
        yield
    finally:
        pytest.main = original
