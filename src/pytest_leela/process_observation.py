"""Conservative evidence of process boundaries during an in-process attempt.

An audit event proves only that a launch was attempted, not what the child
executed. Never retain arguments (commands, paths and environments may be
private). This is observation, not child instrumentation or propagation.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from functools import wraps
from multiprocessing.process import BaseProcess
import os
import sys


# Public audit events cover subprocess and OS launch APIs, including launches
# from threads. Multiprocessing needs a separate start probe: forkserver reuses
# a server, and older Python's internal spawn path emits no public launch event.
# Native extensions, remote workers and pre-existing children can bypass this.
_PROCESS_EVENTS = frozenset({
    "subprocess.Popen", "os.fork", "os.forkpty", "os.posix_spawn", "os.system",
    "os.exec", "os.spawn",
})


class ProcessObservation:
    def __init__(self) -> None:
        self.pid = os.getpid()
        self.event: str | None = None

    def error(self) -> str | None:
        if self.event is None:
            return None
        return (
            "child mutation visibility unverified: process launch observed "
            f"({self.event}); the in-process import hook does not prove which "
            "source a child executed; passing tests are not a survivor verdict"
        )


# A context variable would miss launches from test-created threads. The runner
# is serial; the tuple also supports nested observations without leaking state.
_active: tuple[ProcessObservation, ...] = ()
_installed = False


def _audit(event: str, args: tuple[object, ...]) -> None:
    if event in _PROCESS_EVENTS:
        _record(event)


def _record(event: str) -> None:
    pid = os.getpid()
    for observation in _active:
        # A fork inherits this hook and globals. Do not let the child's later
        # activity mutate its inherited copy of the parent's observation.
        if observation.pid == pid:
            observation.event = event


@contextmanager
def observe_processes() -> Generator[ProcessObservation]:
    """Observe launches only in this scope, across collection and test phases.

    Python audit hooks cannot be removed. Install one inert dispatcher once;
    discard per-attempt state even on exceptions. A scoped BaseProcess.start
    wrapper observes multiprocessing even with a warm forkserver. It delegates
    unchanged and restores the original method; no start mode or wait changes.
    """
    global _active, _installed
    if not _installed:
        sys.addaudithook(_audit)
        _installed = True
    observation = ProcessObservation()
    previous = _active
    original_start = BaseProcess.start

    @wraps(original_start)
    def start(process: BaseProcess) -> None:
        _record("multiprocessing.Process.start")
        original_start(process)

    _active = (*previous, observation)
    setattr(BaseProcess, "start", start)
    try:
        yield observation
    finally:
        setattr(BaseProcess, "start", original_start)
        _active = previous
