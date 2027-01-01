"""Terminal-only observations through official pytest and xdist hooks.

A worker means an in-process protocol or a live, ready xdist node, not a CPU,
thread, or subprocess used by the test itself. Configuration is not evidence.
Nested sessions without this probe remain unobservable.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

import pytest


class WorkerObservation:
    def __init__(self) -> None:
        self.isolated = False
        self.peak = 0
        self.unknown = False
        self.xdist = False

    def summary(self) -> str:
        if self.unknown:
            return "unknown (unsupported plugin or nested pytest execution)"
        if self.peak:
            kind = "xdist workers" if self.xdist else "in-process worker"
            return f"{self.peak} (observed {kind}; nested execution unknown)"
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


def record_isolation() -> None:
    observation = _current.get()
    if observation is not None:
        observation.isolated = True
        observation.unknown = True


class _WorkerProbe:
    def __init__(self, observation: WorkerObservation) -> None:
        self.observation = observation
        self.nodes: set[Any] = set()

    def _check_dispatch(self, config: Any) -> None:
        # Inspect after conftests and collection-time plugins have loaded.
        # Third-party runtest hooks can replace dispatch or nest pytest.
        for name in dir(config.hook):
            if not name.startswith("pytest_runtest"):
                continue
            for impl in getattr(config.hook, name).get_hookimpls():
                module = getattr(impl.function, "__module__", "")
                if impl.plugin is self or module.startswith(("_pytest.", "pytest_leela.", "xdist.")):
                    continue
                self.observation.unknown = True
        if hasattr(config, "workerinput"):
            self.observation.unknown = True

    def pytest_sessionstart(self, session: Any) -> None:
        self._check_dispatch(session.config)

    def pytest_sessionfinish(self, session: Any) -> None:
        # A replacing runtestloop may never enter the protocol at all.
        self._check_dispatch(session.config)

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: Any, nextitem: Any) -> Generator[None, Any, None]:
        self._check_dispatch(item.config)
        self.observation.peak = max(self.observation.peak, 1)
        yield

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodeready(self, node: Any) -> None:
        """A ready node is evidence of a live worker, unlike -n."""
        self.nodes.add(node)
        self.observation.xdist = True
        self.observation.peak = max(self.observation.peak, len(self.nodes))

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: Any, error: Any) -> None:
        self.nodes.discard(node)


@contextmanager
def observe_inner_pytest(enabled: bool, plugins: list[Any]) -> Generator[None]:
    """Attach official hooks without replacing pytest.main or changing dispatch.

    Nested sessions without this plugin are inherently unobservable. The summary
    explicitly leaves their concurrency unknown, even for ordinary serial runs.
    """
    observation = _current.get()
    if observation is not None and enabled:
        plugins.append(_WorkerProbe(observation))
    yield
