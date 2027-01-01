"""Run mutation trials, isolating Django registry targets at startup."""

from __future__ import annotations

import contextlib
import io
from importlib.machinery import PathFinder
import importlib.util
import math
import multiprocessing
import ntpath  # noqa: F401 — keep in sys.modules (see engine.py comment)
import os
import posixpath  # noqa: F401 — same as ntpath
import signal
import site
import sys
import threading
import time
import types
from collections import Counter
from collections.abc import Callable, Generator
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from _pytest.config import ConftestImportFailure

if TYPE_CHECKING:
    from weakref import WeakSet

    from django.apps.registry import Apps
    from django.contrib.admin.sites import AdminSite

# Save references to stdlib path modules.  During self-mutation the inner
# pytest.main() may evict these from sys.modules; we need to restore them
# *without* going through the import machinery (which would trigger
# pytest's assertion rewriter → PurePath → import ntpath → recursion).
_STDLIB_PATH_MODULES = {
    "ntpath": sys.modules["ntpath"],
    "posixpath": sys.modules["posixpath"],
}

import pytest

from pytest_leela.concurrency import observe_inner_pytest, record_isolation
from pytest_leela.import_hook import (
    _exception_evidence,
    _evict_module,
    MutatingFinder,
    clear_target_modules,
    install_hook,
    remove_hook,
)
from pytest_leela.models import Mutant, MutantResult
from pytest_leela.process_observation import ProcessObservation, observe_processes
from pytest_leela.celery_state import refresh_celery_tasks
from pytest_leela.django_state import refresh_django_signals

# Pre-cache Django's clear_url_caches at import time.  Doing the import
# inside _clear_framework_caches() is fragile: during self-mutation the
# import machinery may be in a degraded state (pytest's assertion rewriter
# creates PurePath objects which lazily ``import ntpath`` on Python 3.13,
# causing infinite recursion through find_spec when ntpath is absent from
# sys.modules).  Capturing the reference once at module load avoids the
# problem entirely.
try:
    from django.urls import clear_url_caches

    _django_clear_url_caches: Callable[[], None] | None = clear_url_caches
except ImportError:
    # Django is optional.
    _django_clear_url_caches = None

try:
    from django.apps import apps

    _django_apps: Apps | None = apps
except ImportError:
    # Django is optional.
    _django_apps = None

# Prefixes for modules that should never be evicted between mutation runs.
_KEEP_PREFIXES = (
    "pytest_leela.",
    "_pytest",
    "pytest",
    "pluggy",
    "py.",
    "_py",
)


# Directory names that only ever hold installed (third-party) packages.
_PACKAGE_DIR_NAMES = frozenset({"site-packages", "dist-packages"})


class ProjectModuleScope:
    """Decides which loaded modules are the project's own source.

    Only the project's own modules may be evicted between mutants: they must
    re-import so that mutated code is picked up.  A file counts as project
    source when it lives under *cwd* but not inside the Python environment —
    a virtualenv inside the project (uv's ``.venv``) is under *cwd* too, and
    evicting its packages forces C extensions such as numpy to re-import,
    which CPython refuses ("cannot load module more than once per process").
    """

    def __init__(self, cwd: str | None = None) -> None:
        self.cwd = os.path.join(os.path.abspath(cwd or os.getcwd()), "")
        candidates = {
            sys.prefix,
            sys.base_prefix,
            sys.exec_prefix,
            sys.base_exec_prefix,
            *site.getsitepackages(),
            site.getusersitepackages(),
        }
        roots = {os.path.join(os.path.abspath(c), "") for c in candidates}
        # A root that contains the project itself (a system Python under
        # /usr with the project in /usr/src/app, or ``python -m venv .``)
        # would exclude every project file, so it cannot be used as a root.
        # Packages installed there are still caught by the segment rule.
        self.environment_roots = tuple(
            sorted(r for r in roots if not self.cwd.startswith(r))
        )

    def contains(self, file_path: str) -> bool:
        """Return True if *file_path* is project source under the cwd."""
        if not file_path.startswith(self.cwd):
            return False
        if file_path.startswith(self.environment_roots):
            return False
        relative_parts = file_path[len(self.cwd) :].split(os.sep)
        return _PACKAGE_DIR_NAMES.isdisjoint(relative_parts)

    def module_names(self) -> frozenset[str]:
        """Names of loaded project modules, excluding leela/pytest internals.

        Django's model and admin modules are excluded too, with every project
        module they reference: re-executing them re-registers into
        process-global registries, which Django rejects, and re-importing a
        module they reference would split class identity (a kept model
        subclassing the old copy of a re-imported mixin). Their package
        ancestors stay loaded too, preserving parent/child module identity.
        """
        # The interpreter's entry-point module cannot be re-imported by
        # name. Cold debugger startup (pdb -> rlcompleter -> __main__)
        # needs the original sentinel even when its script lives in cwd.
        # Do not traverse its references: ordinary project dependencies
        # must still be evicted to pick up mutations.
        project = {
            name
            for name, mod in list(sys.modules.items())
            if name != "__main__"
            and mod is not None
            and (f := getattr(mod, "__file__", None)) is not None
            and self.contains(f)
            and not name.startswith(_KEEP_PREFIXES)
        }
        pinned = _referenced_closure(_django_registry_module_names(), project)
        return frozenset(project - pinned)


def _package_reference_names(module: types.ModuleType) -> set[str] | None:
    """Static evidence of intentional package bindings, without executing it.

    Import machinery attaches children to packages even when their initializer
    never referenced them. Those cache links are not registry dependencies.
    Keep names used by initializer code (including nested code), and fall back
    to retaining all references when source is unavailable.
    """
    namespace = vars(module)
    if "__path__" not in namespace:
        return None
    filename = namespace.get("__file__")
    if not isinstance(filename, str):
        return None
    try:
        code = compile(Path(filename).read_bytes(), filename, "exec", dont_inherit=True)
    except (OSError, SyntaxError, ValueError):
        return None
    names: set[str] = set()
    pending = [code]
    while pending:
        code = pending.pop()
        names.update(code.co_names)
        # Literal dynamic imports are intentional
        # references too (e.g. import_module(".helpers", __name__)).
        for constant in code.co_consts:
            if isinstance(constant, str):
                names.add(constant)
                names.add(constant.rsplit(".", 1)[-1])
            elif isinstance(constant, types.CodeType):
                pending.append(constant)
    return names


def _referenced_closure(roots: frozenset[str], candidates: set[str]) -> set[str]:
    """*roots* plus candidate references and package ancestors, transitively.

    A module references another when its namespace holds that module or an
    object (class, function) whose ``__module__`` names it. Automatically
    attached package children are cache links, not dependencies, unless the
    initializer's code references their binding or full module name.
    """
    pinned = set(roots)
    frontier = list(roots)
    expanded: set[str] = set()
    while frontier:
        module_name = frontier.pop()
        if module_name in expanded:
            continue
        expanded.add(module_name)
        # Cached children are not reattached after a parent is re-imported.
        # Ancestors also retain intentional imports, so expand them in this
        # same closure, applying the package cache-link filter below.
        components = module_name.split(".")
        for length in range(1, len(components)):
            ancestor = ".".join(components[:length])
            if ancestor in candidates:
                pinned.add(ancestor)
                frontier.append(ancestor)
        module = sys.modules[module_name]
        reference_names = _package_reference_names(module)
        for binding, value in list(vars(module).items()):
            if (
                isinstance(value, types.ModuleType)
                and value.__name__ == f"{module_name}.{binding}"
                and reference_names is not None
                and binding not in reference_names
                and value.__name__ not in reference_names
            ):
                continue
            dep = (
                value.__name__
                if isinstance(value, types.ModuleType)
                else getattr(value, "__module__", None)
            )
            # Any object may carry a ``__module__`` attribute of any type.
            if isinstance(dep, str) and dep in candidates:
                pinned.add(dep)
                frontier.append(dep)
    return pinned


def _django_registry_module_names() -> frozenset[str]:
    """Loaded Django model and admin modules (and submodules), once set up.

    Re-executing either registers into a process-global registry a second
    time: models warn "Reloading models is not advised" (django/apps/
    registry.py, ``register_model``) and admin raises ``AlreadyRegistered``
    (django/contrib/admin/sites.py, ``register``).  A re-import can also
    re-enter cycles that only resolve in Django's own app-loading order.
    Admin modules are every ``<app>.admin`` plus the module of every
    ModelAdmin registered on any AdminSite (django/contrib/admin/sites.py:
    "all_sites = WeakSet()", each site's ``_registry``).
    """
    if _django_apps is None or not _django_apps.ready:
        # Django absent, or installed but never set up: nothing registered.
        return frozenset()
    roots: list[str] = []
    for config in _django_apps.get_app_configs():
        roots.append(f"{config.name}.admin")
        if config.models_module is not None:
            roots.append(config.models_module.__name__)
    admin_sites = sys.modules.get("django.contrib.admin.sites")
    if admin_sites is not None:
        # None when django.contrib.admin was never imported: no ModelAdmins.
        all_sites = cast("WeakSet[AdminSite]", admin_sites.all_sites)
        for admin_site in list(all_sites):
            for model_admin in list(admin_site._registry.values()):
                roots.append(type(model_admin).__module__)
    packages = tuple(f"{root}." for root in roots)
    return frozenset(
        name for name in sys.modules if name in roots or name.startswith(packages)
    )


def precompute_user_modules(scope: ProjectModuleScope | None = None) -> frozenset[str]:
    """Scan sys.modules once and return the project's own module names.

    This precomputes the set of user modules so that the mutation loop can
    use targeted O(K) operations instead of scanning all ~500-1000 entries
    in sys.modules on every mutant run.
    """
    return (scope or ProjectModuleScope()).module_names()


def _clear_user_modules_fast(known_user_modules: frozenset[str]) -> None:
    """Remove only the precomputed set of user modules from sys.modules.

    O(K) where K is the size of the known set, instead of O(N) where N is
    the total number of modules in sys.modules.
    """
    for name in known_user_modules:
        _evict_module(name)


def _clear_framework_caches() -> None:
    """Clear framework-specific caches that may hold references to user modules.

    Frameworks like Django cache view function references (via URL resolver),
    so mutations won't take effect unless these caches are cleared between
    mutant runs.
    """
    if _django_clear_url_caches is not None:
        _django_clear_url_caches()


def _clear_user_modules(scope: ProjectModuleScope | None = None) -> None:
    """Remove the project's own modules (tests + targets) from sys.modules.

    Keeps stdlib, installed packages (even a virtualenv inside the project)
    and pytest-leela internals intact.  This forces pytest to reimport test
    files on every mutation run so they pick up the current mutant's code
    via the import hook.
    """
    for name in (scope or ProjectModuleScope()).module_names():
        _evict_module(name)


def _notify_watchdog(observe: Callable[[str], None] | None, path: str) -> None:
    """Diagnostics must never alter execution, even for BaseException failures."""
    if observe is not None:
        try:
            observe(path)
        except BaseException:
            pass


@contextlib.contextmanager
def _interrupt_blocked_run(
    seconds: float | None, event: threading.Event,
    observe: Callable[[str], None] | None = None,
) -> Generator[None, None, None]:
    """Back up the cooperative timer with a main-thread interrupt.

    Give pytest one second to stop at the next protocol boundary before
    interrupting a blocked test (notably Condition.wait). Keep this in-process:
    controls and confirmations depend on the same plugin and interpreter state.
    Never steal an alarm owned by the caller. Without POSIX interval timers,
    outside the main thread, or with a caller-owned alarm, leave the existing
    cooperative timer/plugin in charge. Those fallback contexts cannot interrupt
    a blocked test and do not provide a hard execution cap.
    """
    if seconds is None:
        _notify_watchdog(observe, "disabled")
        yield
        return
    if (
        not hasattr(signal, "setitimer")
        or threading.current_thread() is not threading.main_thread()
    ):
        _notify_watchdog(observe, "alarm-unavailable")
        yield
        return
    if signal.getitimer(signal.ITIMER_REAL) != (0.0, 0.0):
        _notify_watchdog(observe, "caller-owned-alarm")
        yield
        return

    def interrupt(signum: int, frame: Any) -> None:
        event.set()
        _notify_watchdog(observe, "alarm-interrupt")
        raise SystemExit("leela: mutant timeout")

    previous = signal.signal(signal.SIGALRM, interrupt)
    try:
        signal.setitimer(signal.ITIMER_REAL, seconds + 1.0)
        _notify_watchdog(observe, "alarm-armed")
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, previous)


class _TimeoutPlugin:
    """Pytest plugin that aborts the run when a timeout event fires."""

    def __init__(self, event: threading.Event, observe: Callable[[str], None] | None = None) -> None:
        self.event = event
        self.observe = observe

    def pytest_runtest_protocol(self, item: Any, nextitem: Any) -> None:
        if self.event.is_set():
            _notify_watchdog(self.observe, "protocol-abort")
            raise SystemExit("leela: mutant timeout")


@dataclass(frozen=True)
class _FailureEvidence:
    phase: str
    nodeid: str
    fingerprint: tuple[object, ...] | None
    # Presentation must not participate in recurrence comparison.
    diagnostic: str = field(compare=False)

    def describe(self) -> str:
        return f"{self.phase}: {self.nodeid}: {self.diagnostic}"


def _failure_evidence(phase: str, nodeid: str, exc: BaseException) -> _FailureEvidence:
    fingerprint, diagnostic = _exception_evidence(exc)
    return _FailureEvidence(phase, nodeid, fingerprint, diagnostic)


class _RunnerPhasePlugin:
    """Private phase observation, registered only when evidence is requested."""

    def __init__(self, collector: _ResultCollector) -> None:
        self.collector = collector

    def pytest_collection(self, session: Any) -> None:
        self.collector.phase = "collection"

    def pytest_collectstart(self, collector: Any) -> None:
        self.collector.last_nodeid = collector.nodeid

    def pytest_collection_finish(self, session: Any) -> None:
        self.collector.collected_ids = [item.nodeid for item in session.items]
        self.collector.phase = "between-tests"

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_setup(self, item: Any) -> Generator[None, Any, None]:
        self.collector.last_nodeid, self.collector.phase = item.nodeid, "setup"
        yield

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_call(self, item: Any) -> Generator[None, Any, None]:
        self.collector.last_nodeid, self.collector.phase = item.nodeid, "call"
        yield

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_teardown(self, item: Any) -> Generator[None, Any, None]:
        self.collector.last_nodeid, self.collector.phase = item.nodeid, "teardown"
        yield
        self.collector.phase = "between-tests"

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_sessionfinish(self, session: Any) -> Generator[None, Any, None]:
        self.collector.phase = "session-teardown"
        yield
        self.collector.phase = "finished"


class _ResultCollector:
    """Minimal pytest plugin to collect test results."""

    def __init__(self, timed_out: threading.Event | None = None) -> None:
        self.timed_out = timed_out
        self.phase = "initialization"
        self.last_nodeid: str | None = None
        self.collected_ids: list[str] = []
        self.assertion_failures: set[str] = set()
        self.passed: list[str] = []
        self.failed: list[str] = []
        self.errors: list[str] = []
        self.collection_errors: list[str] = []  # "nodeid: summary" entries
        self.collection_error_ids: list[str] = []
        self.failure_evidence: dict[tuple[str, str], _FailureEvidence] = {}
        self.total = 0
        self.session_started = False
        # Why a conftest or test module called pytest.exit() at import.
        self.deliberate_exit: str | None = None
        # Collection reports caused by a conftest that failed to import, or
        # by a module that called pytest.exit() at import.
        self.conftest_failure_ids: set[str] = set()
        self.exit_ids: set[str] = set()
        # pytest 7 reports such a failure on the Session (empty nodeid); it
        # is then recorded under the conftest's path.
        self._session_conftest_failure: str | None = None

    def pytest_sessionstart(self, session: Any) -> None:
        self.session_started = True

    @pytest.hookimpl(hookwrapper=True)
    def pytest_load_initial_conftests(self) -> Generator[None, Any, None]:
        # pytest wraps a conftest's import error as ConftestImportFailure,
        # raised ``from`` the original (_pytest/config/__init__.py, pytest
        # 7.0 to 9: "raise ConftestImportFailure(...) from e").
        outcome = yield
        if outcome.excinfo is None:
            return
        exc = outcome.excinfo[1]
        if not isinstance(exc, ConftestImportFailure):
            return
        cause = exc.__cause__
        if isinstance(cause, pytest.exit.Exception):
            self.deliberate_exit = _conftest_exit_label(cause)
        else:
            # No collect report exists for it: snapshot the actual cause now.
            nodeid = os.path.relpath(exc.path)
            evidence = _failure_evidence(
                "import", nodeid, exc if cause is None else cause
            )
            self.failure_evidence[("import", nodeid)] = evidence
            self.collection_errors.append(f"{nodeid}: {evidence.diagnostic}")

    def pytest_exception_interact(self, node: Any, call: Any, report: Any) -> None:
        # A conftest first loaded during collection fails as a collection
        # error; pytest passes the exception here before the collect report.
        if self.timed_out is not None and self.timed_out.is_set():
            return
        exc = call.excinfo.value
        if isinstance(exc, ConftestImportFailure):
            nodeid = report.nodeid
            if not nodeid:
                nodeid = os.path.relpath(exc.path)
                self._session_conftest_failure = nodeid
            self.conftest_failure_ids.add(nodeid)
            if isinstance(exc.__cause__, pytest.exit.Exception):
                self.exit_ids.add(nodeid)
                self.deliberate_exit = _conftest_exit_label(exc.__cause__)
        elif isinstance(exc, SystemExit) and getattr(report, "when", None) not in (
            "call", "setup", "teardown"
        ):
            # pytest 7 turns collection-time SystemExit into a collect report;
            # newer pytest aborts with INTERNAL_ERROR. Neither is evidence of
            # a test exercising the mutant, even if a clean control passes.
            self.exit_ids.add(report.nodeid)
            self.deliberate_exit = f"SystemExit during collection ({exc})"
        elif isinstance(exc, pytest.exit.Exception):
            # A test module that exits at import, as one that skips, or a
            # conftest collection hook that exits: no kill.
            self.exit_ids.add(report.nodeid)
            self.deliberate_exit = _collection_exit_label(node, exc)
        phase = (
            report.when
            if getattr(report, "when", None) in ("call", "setup", "teardown")
            else "collection"
        )
        nodeid = report.nodeid or self._session_conftest_failure or node.nodeid
        if isinstance(exc, ConftestImportFailure) and exc.__cause__ is not None:
            exc = exc.__cause__
        if phase == "call" and isinstance(exc, AssertionError):
            self.assertion_failures.add(nodeid)
        self.failure_evidence[(phase, nodeid)] = _failure_evidence(phase, nodeid, exc)

    def pytest_runtest_logreport(self, report: Any) -> None:
        if report.when == "call":
            self.total += 1
        # Pytest can turn the hard-deadline SystemExit into a failed report.
        # Only reports observed before the typed deadline event are evidence
        # of a test failure; the interrupt itself must remain a timeout kill.
        if report.failed and self.timed_out is not None and self.timed_out.is_set():
            return
        if report.when == "call":
            if report.passed:
                self.passed.append(report.nodeid)
            elif report.failed:
                self.failed.append(report.nodeid)
        elif report.when in ("setup", "teardown") and report.failed:
            self.errors.append(report.nodeid)
        if report.failed:
            # A plugin may synthesize a failed report without an exception.
            # exception_interact replaces this only when real evidence exists.
            self.failure_evidence.setdefault(
                (report.when, report.nodeid),
                _FailureEvidence(
                    report.when,
                    report.nodeid,
                    None,
                    "exception evidence unavailable; "
                    + getattr(report, "longreprtext", "no exception detail"),
                ),
            )

    def pytest_collectreport(self, report: Any) -> None:
        # The Session's own report (empty nodeid) otherwise only echoes an
        # earlier module's failure ("stopping after 1 failures" under -x).
        nodeid = report.nodeid or self._session_conftest_failure
        if report.failed and nodeid:
            summary = _exception_summary(report.longreprtext)
            self.collection_error_ids.append(nodeid)
            self.collection_errors.append(
                nodeid if summary is None else f"{nodeid}: {summary}"
            )
            self.failure_evidence.setdefault(
                ("collection", nodeid),
                _FailureEvidence(
                    "collection",
                    nodeid,
                    None,
                    "exception evidence unavailable; " + report.longreprtext,
                ),
            )


def _conftest_exit_label(cause: BaseException) -> str:
    return f"conftest called pytest.exit() at import ({cause})"


def _collection_exit_label(node: Any, exc: BaseException) -> str:
    """Name what called pytest.exit() during collection by its node kind."""
    if isinstance(node, pytest.Module):
        return f"test module {node.nodeid} called pytest.exit() at import ({exc})"
    kind = type(node).__name__
    return f"pytest.exit() while collecting {kind} {node.name} ({exc})"


def _exception_summary(text: str) -> str | None:
    """Return the last non-blank line of *text* without pytest's "E" marker.

    That line is the exception summary, rendered "Type: message" as a
    conftest's pre-session failure is.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1].removeprefix("E   ") if lines else None


# Exit codes meaning the inner pytest run actually executed the tests.
_COMPLETED_EXIT_CODES = (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED)
_KNOWN_EXIT_CODES = frozenset(code.value for code in pytest.ExitCode)


def _exit_code_label(exit_code: int) -> str:
    """``INTERRUPTED`` for a pytest exit code, the number for anything else.

    A plugin can set any integer as the session exit status.
    """
    if exit_code in _KNOWN_EXIT_CODES:
        return pytest.ExitCode(exit_code).name
    return f"exit code {exit_code}"


def _inner_run_error(exit_code: int, collector: _ResultCollector) -> str | None:
    """Explain why an inner run that no test failed did not test the mutant.

    Returns None when pytest completed and executed at least one test. A
    survivor still requires the separate child-visibility check in result_for.
    """
    if exit_code not in _COMPLETED_EXIT_CODES:
        reason = f"pytest exited with {_exit_code_label(exit_code)}"
    elif collector.total == 0:
        reason = "no tests ran"
    else:
        return None
    if collector.collection_errors:
        reason += f" ({'; '.join(collector.collection_errors)})"
    return reason


class _PreferMutationFinder:
    """Keep the mutant ahead of the inner pytest assertion rewriter."""

    def __init__(self, finder: MutatingFinder) -> None:
        self.finder = finder

    @pytest.hookimpl(tryfirst=True)
    def pytest_load_initial_conftests(self) -> None:
        # The inner pytest installs its rewriter before this hook. Move only
        # our finder, leaving assertion rewriting available to other imports.
        sys.meta_path.remove(self.finder)
        sys.meta_path.insert(0, self.finder)


class _OptimizeOrder:
    def __init__(self, test_times: dict[str, float], preferred_test: str | None = None) -> None:
        self.test_times = test_times
        self.preferred_test = preferred_test

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(
        self, items: list[pytest.Item]
    ) -> Generator[None, None, None]:
        # Sort only what pytest actually selected, after other collection hooks.
        yield

        def duration(item: pytest.Item) -> float:
            elapsed = self.test_times.get(item.nodeid, math.inf)
            return elapsed if math.isfinite(elapsed) and elapsed >= 0 else math.inf

        # Keep pytest's parent transitions and parametrized fixture order.
        # A callspec may include a high-scope fixture parameter, not just test args.
        def group(item: pytest.Item) -> int:
            return id(item) if getattr(item, "callspec", None) is not None else id(item.parent)

        within_files = [
            item
            for _, batch in groupby(items, key=group)
            for item in sorted(batch, key=duration)
        ]
        items[:] = _fastest_file_blocks(within_files, duration)
        # Promote one selected item, leaving the timing order of the rest intact.
        # Unlike cold timing ordering, a warm hint can cross fixture boundaries.
        for index, item in enumerate(items):
            if item.nodeid == self.preferred_test:
                items.insert(0, items.pop(index))
                break


def _module_for_item(item: pytest.Item) -> pytest.Module | None:
    parent = item.parent
    while parent is not None:
        if isinstance(parent, pytest.Module):
            return parent
        parent = getattr(parent, "parent", None)
    return None


def _fastest_file_blocks(
    items: list[pytest.Item], duration: Callable[[pytest.Item], float]
) -> list[pytest.Item]:
    blocks = [(module, list(batch)) for module, batch in groupby(items, key=_module_for_item)]
    # Repeated files were not originally contiguous. Don't collapse or cross
    # those transitions, even if a plugin collected the same path twice.
    occurrences = Counter(module.path for module, _ in blocks if module is not None)

    def region(block: tuple[pytest.Module | None, list[pytest.Item]]) -> object:
        module, batch = block
        if (
            module is None
            or occurrences[module.path] != 1
            or any(getattr(item, "callspec", None) is not None for item in batch)
        ):
            return id(batch)
        # Move complete sibling file blocks, never across directory/package
        # transitions or across a file participating in fixture parametrization.
        return module.parent

    return [
        item
        for _, neighboring in groupby(blocks, key=region)
        for _, batch in sorted(neighboring, key=lambda block: sum(map(duration, block[1])))
        for item in batch
    ]



class InnerSession:
    """One pytest run against the selected import state.

    ``finder`` is the mutating import hook, or None for a run that must not
    mutate anything (the baseline).  ``exitfirst`` stops at the first
    failure, which is all a mutant needs; the baseline runs everything so
    it can name every failing test.
    """

    def __init__(
        self,
        finder: MutatingFinder | None,
        test_ids: list[str] | None,
        test_dir: str | None,
        scope: ProjectModuleScope,
        known_user_modules: frozenset[str] | None = None,
        test_times: dict[str, float] | None = None,
        exitfirst: bool = True,
        optimize_order: bool = False,
        preferred_test: str | None = None,
    ) -> None:
        self.optimize_order = optimize_order
        self.preferred_test = preferred_test
        self.finder = finder
        self.test_ids = test_ids
        self.test_dir = test_dir
        self.scope = scope
        self.known_user_modules = known_user_modules
        self.test_times = test_times
        self.ordering_times = test_times
        self.exitfirst = exitfirst
        self.timed_out = threading.Event()
        self.collector = _ResultCollector(self.timed_out)
        self.exit_code: int = pytest.ExitCode.OK
        self.crash: str | None = None
        self.elapsed = 0.0
        self._signal_reloader: Any = None
        self.process_observation: ProcessObservation | None = None
        from pytest_leela.runner_evidence import enabled

        self.capture_evidence = enabled()
        self.timeout_seconds: float | None = None
        self.watchdog: dict[str, Any] = {}
        self.deadline_snapshot: dict[str, Any] | None = None
        self.runner_thread_id: int | None = None
        self.runner_thread_is_main: bool | None = None

    @property
    def import_errors(self) -> list[str]:
        """Exceptions raised while executing mutated source in this run."""
        return [] if self.finder is None else self.finder.import_errors

    def _target_module_names(self) -> list[str]:
        return [] if self.finder is None else list(self.finder.target_modules)

    def _evict(self) -> None:
        # Clear target modules by name (they may lack __file__ when loaded
        # through the mutating import hook) and test modules by file path
        # (they cache direct references to target functions via
        # ``from target.X import func``).
        clear_target_modules(self._target_module_names())
        if self.known_user_modules is not None:
            _clear_user_modules_fast(self.known_user_modules)
        else:
            _clear_user_modules(self.scope)
        _clear_framework_caches()

    def _args(self) -> list[str]:
        # Disable the leela plugin to prevent recursion.
        args: list[str] = [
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
        if self.exitfirst:
            args.append("-x")
        if self.test_ids:
            args.extend(self.test_ids)
        elif self.test_dir:
            args.append(self.test_dir)
        return args

    def run(self) -> InnerSession:
        """Evict, run pytest in-process, restore interpreter state."""
        start = time.monotonic()
        modules = self.known_user_modules
        if modules is None:
            modules = self.scope.module_names()
        modules = modules | frozenset(self._target_module_names())
        with (
            refresh_celery_tasks(modules, self.scope.contains),
            refresh_django_signals(modules, self.scope.contains) as signal_reloader,
        ):
            self._signal_reloader = signal_reloader
            self._run_evicted()
        self.elapsed = time.monotonic() - start
        from pytest_leela.runner_evidence import write_attempt

        try:
            write_attempt(self)
        except BaseException:
            # This private sidecar is observational, never a runner verdict.
            pass
        return self

    def run_isolated(self) -> InnerSession:
        """Load a model mutation before Django builds its registries.

        A failed app import can leave pytest-django's DB blocker installed.
        Neither that interpreter nor a registry with replaced classes is safe
        for a control, a confirmation, or even the next unrelated trial.
        """
        if self.finder is not None:
            remove_hook(self.finder)
        record_isolation()
        start = time.monotonic()
        context = multiprocessing.get_context("spawn")
        try:
            with ProcessPoolExecutor(max_workers=1, mp_context=context) as worker:
                outcome = worker.submit(
                    _django_trial, self.finder, self.test_ids, self.test_dir, self.scope,
                    self.test_times, self.ordering_times, self.optimize_order, self.preferred_test,
                ).result()
        except BrokenProcessPool as exc:
            self.crash = f"Django trial exited without a result: {exc}"
        else:
            (self.collector, self.finder, self.exit_code, self.crash,
             self.process_observation, expired) = outcome
            if expired:
                self.timed_out.set()
        self.elapsed = time.monotonic() - start
        return self

    def _run_evicted(self) -> None:
        self._evict()
        try:
            self._run_pytest()
        finally:
            if self.finder is not None:
                remove_hook(self.finder)
            self._evict()

            # Safety net: remove any stale MutatingFinders left on
            # sys.meta_path from crashed previous runs.
            sys.meta_path[:] = [
                f for f in sys.meta_path if not isinstance(f, MutatingFinder)
            ]

            # Restore stdlib path modules that may have been evicted during
            # cleanup.  Must use direct dict assignment — ``import ntpath``
            # would go through the import machinery, hitting pytest's
            # assertion rewriter → PurePath → import ntpath → recursion.
            for mod_name, mod_obj in _STDLIB_PATH_MODULES.items():
                sys.modules.setdefault(mod_name, mod_obj)

    def _observe_watchdog(self, path: str) -> None:
        if not self.capture_evidence:
            return
        self.watchdog[path] = True
        if path in ("alarm-interrupt", "timer-fired") and self.deadline_snapshot is None:
            self.deadline_snapshot = {
                "phase": self.collector.phase,
                "nodeid": self.collector.last_nodeid,
                "first_killer": self.collector.failed[0] if self.collector.failed else None,
            }
            frame = sys._current_frames().get(self.runner_thread_id or 0)
            stack = []
            try:
                for _ in range(32):
                    if frame is None:
                        break
                    stack.append([frame.f_globals.get("__name__"), frame.f_code.co_name, frame.f_lineno])
                    frame = frame.f_back
            finally:
                del frame
            self.deadline_snapshot["stack"] = stack

    def _deadline(self) -> None:
        self.timed_out.set()
        _notify_watchdog(self._observe_watchdog, "timer-fired")

    def _run_pytest(self) -> None:
        self.runner_thread_id = threading.get_ident()
        self.runner_thread_is_main = threading.current_thread() is threading.main_thread()
        # Snapshot sys.meta_path and sys.modules right BEFORE the inner
        # pytest.main() call.  Each inner run adds its own hooks
        # (AssertionRewritingHook, etc.) and imports modules.  Without
        # restoring after each run, hooks accumulate across 300+ mutant
        # runs and break test collection/execution.
        #
        # IMPORTANT: save full sys.modules snapshot (not just keys).
        # During self-mutation, mutated cleanup code (e.g. _clear_user_modules
        # with ``and`` → ``or``) can mass-evict stdlib modules.  We must
        # restore them after each inner run.
        saved_meta_path = sys.meta_path[:]
        # importlib_metadata's first import deletes this classmethod while
        # installing its own distribution finder. Restoring only meta_path
        # removes that finder but otherwise leaves plugin discovery disabled.
        # Preserve the raw descriptor (not a newly bound method), including
        # its absence when the backport was already imported by the caller.
        saved_distribution_finder = vars(PathFinder).get("find_distributions")
        saved_modules = dict(sys.modules)

        # Set up per-mutant timeout to prevent infinite loops from
        # control-flow mutations (e.g. break→continue).
        timer: threading.Timer | None = None
        timeout_seconds: float | None = None
        if self.test_times is not None and self.test_ids:
            total_expected = sum(self.test_times.get(t, 1.0) for t in self.test_ids)
            timeout_seconds = max(2 * total_expected + 1.0, 5.0)
            self.timeout_seconds = timeout_seconds
            timer = threading.Timer(timeout_seconds, self._deadline)
            timer.daemon = True
            _notify_watchdog(self._observe_watchdog, "timer-armed")
            timer.start()

        plugins: list[Any] = [self.collector]
        if self.capture_evidence:
            plugins.append(_RunnerPhasePlugin(self.collector))
        if self._signal_reloader is not None:
            plugins.append(self._signal_reloader)
        if timer is not None:
            plugins.append(_TimeoutPlugin(self.timed_out, self._observe_watchdog))
        if self.finder is not None:
            plugins.append(_PreferMutationFinder(self.finder))
        if self.optimize_order and self.test_ids and (self.ordering_times or self.preferred_test):
            plugins.append(_OptimizeOrder(self.ordering_times or {}, self.preferred_test))

        # Run pytest in-process (suppress noisy output)
        try:
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
                _interrupt_blocked_run(timeout_seconds, self.timed_out, self._observe_watchdog),
                observe_inner_pytest(self.finder is not None, plugins),
                observe_processes() as process_observation,
            ):
                self.process_observation = process_observation
                self.exit_code = pytest.main(self._args(), plugins=plugins)
        except KeyboardInterrupt:
            raise
        except BaseException as exc:
            # Recorded, not raised: a crash is a verdict about this mutant
            # (see result_for), and the outer session must keep running.
            # BaseException adds pytest's Skipped, which a conftest can
            # raise at import and pytest.main does not catch.
            # pytest-django imports models before collection. A target
            # exception escaping setup needs the same clean control and
            # recurrence proof as an import failure during collection.
            if (self.finder and self.finder._import_failures
                    and self.finder._import_failures[-1][1] == _exception_evidence(exc)[0]):
                self.exit_code = pytest.ExitCode.USAGE_ERROR
            else:
                self.crash = f"pytest crashed: {type(exc).__name__}: {exc}"
        finally:
            if timer is not None:
                timer.cancel()
                _notify_watchdog(self._observe_watchdog, "timer-cancelled")

            # Restore meta_path: removes hooks that inner pytest.main()
            # added (AssertionRewritingHook etc.).  The saved snapshot
            # includes our MutatingFinder + the outer session's hooks,
            # so outer state is preserved.
            sys.meta_path[:] = saved_meta_path
            if saved_distribution_finder is not None:
                setattr(PathFinder, "find_distributions", saved_distribution_finder)

            # Restore any modules evicted during the inner run (e.g. by
            # mutated cleanup code).  Then remove project modules that the
            # inner run added (installed packages it imported stay loaded).
            sys.modules.update(saved_modules)
            for key in list(sys.modules.keys()):
                if key not in saved_modules:
                    mod = sys.modules.get(key)
                    mod_file = (
                        getattr(mod, "__file__", None) if mod is not None else None
                    )
                    if mod_file is not None and self.scope.contains(mod_file):
                        _evict_module(key)

    def failures(self) -> list[str]:
        """Tests that failed in the call phase, then setup/teardown errors."""
        return self.collector.failed + self.collector.errors

    def error(self) -> str | None:
        """Why the run did not test anything, or None if tests completed."""
        if self.crash is not None:
            return self.crash
        if self.collector.deliberate_exit is not None:
            return self.collector.deliberate_exit
        return _inner_run_error(self.exit_code, self.collector)

    def _failure_diagnostics(self) -> str:
        return "; ".join(e.describe() for e in self.collector.failure_evidence.values())

    def inconclusive_failures(self) -> list[_FailureEvidence]:
        """Return immutable setup/teardown/collection/import evidence.

        Callers first classify the session, so this only gathers causal
        evidence after definite kills and runner errors have been excluded.

        Import errors are recorded even when the test catches them, so they
        are only treated as inconclusive when they actually broke a conftest
        before the session started (no collection report was produced) or
        when combined with a collection/setup failure that proves they
        propagated.
        """
        evidence = self.collector.failure_evidence
        failures = [
            e
            for (phase, nodeid), e in evidence.items()
            if phase in ("setup", "teardown") and nodeid in self.collector.errors
        ]
        failures.extend(
            evidence[("collection", nodeid)]
            for nodeid in self.collector.collection_error_ids
            if nodeid not in self.collector.exit_ids
        )
        # Import errors matter only when they actually caused a failure.
        conftest_import_failed = (
            self.exit_code == pytest.ExitCode.USAGE_ERROR
            and not self.collector.session_started
        )
        if not failures and conftest_import_failed and self.import_errors:
            # Before session start, only initial conftest imports produced
            # collector snapshots; no collection or runtest reports exist.
            failures.extend(evidence.values())
            if not failures:
                # A plugin can replace ConftestImportFailure with UsageError
                # before our hook sees it. The loader's immutable snapshot
                # still names the actual target exception and its cause.
                finder = cast(MutatingFinder, self.finder)  # import_errors is nonempty
                failures.extend(
                    _FailureEvidence("import", name, fingerprint, diagnostic)
                    for name, fingerprint, diagnostic in finder._import_failures
                )
        return failures

    def result_for(self, mutant: Mutant) -> MutantResult:
        """Classify this run as a kill, a survival or an error for *mutant*."""
        collector = self.collector
        test_ids_run = collector.passed + collector.failed + collector.errors
        # A deadline must not erase a call failure already observed. A run
        # interrupted later is not eligible to seed an ordering hint.
        if collector.failed and (
            self.timed_out.is_set()
            or (self.crash is None and collector.deliberate_exit is None)
        ):
            return MutantResult(
                mutant=mutant,
                killed=True,
                tests_run=collector.total,
                killing_test=collector.failed[0],
                assertion_backed=bool(collector.assertion_failures)
                and not self.timed_out.is_set() and self.error() is None,
                verified_killing_test=(
                    collector.failed[0]
                    if not self.timed_out.is_set() and self.error() is None else None
                ),
                time_seconds=self.elapsed,
                test_ids_run=test_ids_run,
                killing_tests=collector.failed[:],
            )
        if self.timed_out.is_set():
            # An infinite loop introduced by the mutant, whether pytest
            # caught the timeout's SystemExit or let it escape: a real kill.
            return MutantResult(
                mutant=mutant,
                killed=True,
                tests_run=collector.total,
                killing_test="<timeout>",
                time_seconds=self.elapsed,
                test_ids_run=[] if self.crash is not None else test_ids_run,
                killing_tests=["<timeout>"],
            )
        if self.crash is not None:
            return MutantResult(
                mutant=mutant,
                killed=False,
                tests_run=collector.total,
                killing_test=None,
                time_seconds=self.elapsed,
                test_ids_run=[],
                killing_tests=[],
                error=self.crash,
            )
        if collector.deliberate_exit is not None:
            return MutantResult(
                mutant=mutant,
                killed=False,
                tests_run=collector.total,
                killing_test=None,
                time_seconds=self.elapsed,
                test_ids_run=test_ids_run,
                killing_tests=[],
                error=collector.deliberate_exit,
            )
        inconclusive = self.inconclusive_failures()
        if inconclusive:
            base = self.error() or "setup/teardown/collection/import failure"
            phases = "; ".join(e.describe() for e in inconclusive)
            return MutantResult(
                mutant=mutant,
                killed=False,
                tests_run=collector.total,
                killing_test=None,
                time_seconds=self.elapsed,
                test_ids_run=test_ids_run,
                killing_tests=[],
                error=f"inconclusive: {base}; phases: {phases}",
            )
        if collector.total == 0 or self.exit_code not in _COMPLETED_EXIT_CODES:
            error = self.error()
            if error is None:
                error = (
                    "no tests ran"
                    if collector.total == 0
                    else f"pytest exited with {_exit_code_label(self.exit_code)}"
                )
            return MutantResult(
                mutant=mutant,
                killed=False,
                tests_run=collector.total,
                killing_test=None,
                time_seconds=self.elapsed,
                test_ids_run=test_ids_run,
                killing_tests=[],
                error=error,
            )
        # A passing child assertion cannot establish survival of a mutation
        # installed only in this interpreter. Preserve definite failures,
        # timeouts and earlier runner diagnostics, but do not score this pass.
        child_error = (
            self.process_observation.error()
            if self.process_observation is not None else None
        )
        return MutantResult(
            mutant=mutant,
            killed=False,
            tests_run=collector.total,
            killing_test=None,
            time_seconds=self.elapsed,
            test_ids_run=test_ids_run,
            killing_tests=[],
            error=child_error,
        )


def _django_trial(
    finder: MutatingFinder | None, test_ids: list[str] | None, test_dir: str | None,
    scope: ProjectModuleScope, test_times: dict[str, float] | None,
    ordering_times: dict[str, float] | None, optimize_order: bool, preferred_test: str | None,
) -> tuple[_ResultCollector, MutatingFinder | None, int, str | None, ProcessObservation | None, bool]:
    session = InnerSession(
        finder, test_ids, test_dir, scope, test_times=test_times, exitfirst=finder is not None,
        optimize_order=optimize_order, preferred_test=preferred_test,
    )
    session.ordering_times = ordering_times
    if finder is not None:
        sys.meta_path.insert(0, finder)
    session._run_pytest()
    session.collector.timed_out = None  # threading.Event belongs to this interpreter
    return (session.collector, finder, session.exit_code, session.crash,
            session.process_observation, session.timed_out.is_set())


def _kill_from_inconclusive(
    session: InnerSession, mutant: Mutant, inconclusive: list[_FailureEvidence]
) -> MutantResult:
    """Build a kill result after an inconclusive failure recurred."""
    collector = session.collector
    test_ids_run = collector.passed + collector.failed + collector.errors
    killing_tests: list[str] = []
    for evidence in inconclusive:
        if evidence.phase == "import":
            killing_tests.extend(f"<import of {label}>" for label in session.import_errors)
        else:
            killing_tests.append(evidence.nodeid)
    return MutantResult(
        mutant=mutant,
        killed=True,
        tests_run=collector.total,
        killing_test=killing_tests[0],
        time_seconds=session.elapsed,
        test_ids_run=test_ids_run,
        killing_tests=killing_tests,
    )


def run_control(
    test_ids: list[str] | None,
    test_dir: str | None,
    known_user_modules: frozenset[str],
    scope: ProjectModuleScope,
    *,
    optimize_order: bool = False,
    preferred_test: str | None = None,
    ordering_times: dict[str, float] | None = None,
    isolated: bool = False,
) -> InnerSession:
    """Run the same test selection and ordering with no mutation applied.

    This uses the same execution mode as the mutant to prove
    that a setup/teardown/collection/import failure is caused by the mutant
    rather than by ambient flakiness or process state.
    """
    session = InnerSession(
        None,
        test_ids,
        test_dir,
        scope,
        known_user_modules=known_user_modules,
        exitfirst=False,
        optimize_order=optimize_order,
        preferred_test=preferred_test,
    )
    # Match mutant ordering without enabling the mutant timer on the control.
    session.ordering_times = ordering_times
    return session.run_isolated() if isolated else session.run()


def run_tests_for_mutant(
    mutant: Mutant,
    target_sources: dict[str, str],
    module_to_file: dict[str, str],
    test_ids: list[str] | None = None,
    test_dir: str | None = None,
    known_user_modules: frozenset[str] | None = None,
    test_times: dict[str, float] | None = None,
    scope: ProjectModuleScope | None = None,
    *,
    optimize_order: bool = False,
    preferred_test: str | None = None,
) -> MutantResult:
    """Run tests against a single mutant, return the result.

    When a setup/teardown/collection/import failure occurs with no ordinary
    call-phase failure, the result is initially inconclusive.  We then run a
    clean unmutated control through the same selected tests/path.  If the
    control also fails, the failure is ambient and reported as an error.  If
    the control passes, we re-run the mutant once; only if the same failure
    recurs do we count the mutant as killed.
    """
    scope = scope or ProjectModuleScope()
    pinned = _django_registry_module_names()
    isolated = mutant.point.module_name in pinned
    # Do not evict a registered model merely because another file in the
    # same batch is currently being mutated.
    if pinned:
        target_sources = {
            name: source for name, source in target_sources.items()
            if name == mutant.point.module_name or name not in pinned
        }
    finder = install_hook(target_sources, mutant, module_to_file)
    session = InnerSession(
        finder,
        test_ids,
        test_dir,
        scope,
        known_user_modules=known_user_modules,
        test_times=test_times,
        optimize_order=optimize_order,
        preferred_test=preferred_test,
    )
    run = InnerSession.run_isolated if isolated else InnerSession.run
    result = run(session).result_for(mutant)

    # Call failures do not need a separate clean run. Optimize-order callers
    # are responsible for ensuring their tests are independent of order.
    if result.status != "error" or not (result.error or "").startswith(
        "inconclusive:"
    ):
        return result

    control_known = known_user_modules or precompute_user_modules(scope)
    control = run_control(
        test_ids, test_dir, control_known, scope,
        optimize_order=optimize_order,
        preferred_test=preferred_test, ordering_times=test_times, isolated=isolated,
    )
    if control.error() is not None or control.failures():
        reason = control.error()
        if reason is None:
            reason = f"failed: {', '.join(control.failures())}"
        details = control._failure_diagnostics()
        if details:
            reason += f"; {details}"
        return MutantResult(
            mutant=mutant,
            killed=False,
            tests_run=session.collector.total,
            killing_test=None,
            time_seconds=session.elapsed,
            test_ids_run=[],
            killing_tests=[],
            error=(
                f"inconclusive: control run also failed ({reason}); "
                f"original result: {result.error}"
            ),
        )

    inconclusive = session.inconclusive_failures()
    finder2 = install_hook(target_sources, mutant, module_to_file)
    session2 = InnerSession(
        finder2,
        test_ids,
        test_dir,
        scope,
        known_user_modules=control_known,
        test_times=test_times,
        optimize_order=optimize_order,
        preferred_test=preferred_test,
    )
    confirmation = run(session2).result_for(mutant)
    if (
        confirmation.status == "error"
        and (confirmation.error or "").startswith("inconclusive:")
        and all(e.fingerprint is not None for e in inconclusive)
        and session2.inconclusive_failures() == inconclusive
    ):
        return _kill_from_inconclusive(session2, mutant, inconclusive)

    confirmation_reason = confirmation.error or session2._failure_diagnostics()
    if not confirmation_reason and confirmation.killing_tests:
        confirmation_reason = f"killed by: {', '.join(confirmation.killing_tests)}"
    return MutantResult(
        mutant=mutant,
        killed=False,
        tests_run=session2.collector.total,
        killing_test=None,
        time_seconds=session2.elapsed,
        test_ids_run=[],
        killing_tests=[],
        error=(
            "inconclusive: same-failure recurrence was not established "
            "on confirmation; "
            f"original result: {result.error}; "
            f"control: passed (tests_run={control.collector.total}); "
            f"confirmation: {confirmation.status} (tests_run={confirmation.tests_run}; "
            f"{confirmation_reason})"
        ),
    )


def _raise_bytecode_scan_error(error: OSError) -> None:
    raise error


def _prepare_source_bytecode(
    scope: ProjectModuleScope, target_files: list[str] | None = None
) -> None:
    """Discard only local source caches before a fresh, unmutated run.

    Timestamp caches can accept changed source of the same size and mtime,
    including pytest's assertion-rewritten tests. Installed packages stay out.
    """
    sources = {Path(os.path.abspath(path)) for path in target_files or []}
    for directory, subdirs, files in os.walk(
        scope.cwd, onerror=_raise_bytecode_scan_error
    ):
        subdirs[:] = [
            name
            for name in subdirs
            if scope.contains(os.path.join(directory, name) + os.sep)
        ]
        sources.update(Path(directory, name) for name in files if name.endswith(".py"))
    for source in sources:
        cache = Path(importlib.util.cache_from_source(str(source)))
        cache.unlink(missing_ok=True)
        for rewritten in cache.parent.glob(
            f"{source.stem}.{sys.implementation.cache_tag}-pytest-*.pyc"
        ):
            rewritten.unlink(missing_ok=True)


def run_baseline(
    test_ids: list[str] | None,
    test_dir: str | None,
    known_user_modules: frozenset[str],
    scope: ProjectModuleScope,
    *, isolated: bool = False,
) -> InnerSession:
    """Run the tests once with no import hook installed: nothing is mutated."""
    _prepare_source_bytecode(scope)
    session = InnerSession(
        None,
        test_ids,
        test_dir,
        scope,
        known_user_modules=known_user_modules,
        exitfirst=False,
    )
    return session.run_isolated() if isolated else session.run()
