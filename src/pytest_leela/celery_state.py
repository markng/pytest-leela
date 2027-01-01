"""Transactional refresh of Celery registrations owned by reloaded modules.

Celery is optional: inspect already-loaded state, never import/finalize an app.
Celery's name-deduplicating registry otherwise retains the pre-mutation body.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import sys
import types
from typing import Any


def _functions(callback: Any) -> Iterator[types.FunctionType]:
    """Celery's shared-task finalizer closes directly over its task function."""
    if isinstance(callback, types.FunctionType):
        yield callback
        for cell in callback.__closure__ or ():
            try:
                value = cell.cell_contents
            except ValueError:
                continue
            if isinstance(value, types.FunctionType):
                yield value


@contextmanager
def refresh_celery_tasks(
    module_names: frozenset[str],
    contains: Callable[[str], bool] = lambda path: False,
) -> Iterator[None]:
    """Detach only task entries/callbacks from reloaded modules, then restore.

    Never access ``app.tasks`` (it finalizes lazy apps), clear whole registries,
    or reset configuration, results, signals, or unrelated callbacks.
    Runs must be serial, as required by the in-process runner itself.
    """
    state: Any = sys.modules.get("celery._state")
    if state is None:
        yield
        return

    reload_names = set(module_names)

    def remember(fun: Any) -> None:
        if isinstance(fun, types.MethodType):
            fun = fun.__func__
        if (isinstance(fun, types.FunctionType)
                and fun.__module__ not in sys.modules
                and contains(fun.__code__.co_filename)):
            # A previous inner run already evicted the module, but its task
            # and finalizer still retain its function. It must re-import too.
            reload_names.add(fun.__module__)

    def owned(task: Any) -> bool:
        return type(task).__module__ in reload_names

    def owned_callback(callback: Any) -> bool:
        return any(fun.__module__ in reload_names for fun in _functions(callback))

    callbacks = state._on_app_finalizers
    # Hold strong references for the transaction; no app creation/finalization.
    apps = [(app, app._tasks, dict(app._tasks)) for app in list(state._get_active_apps())]
    for callback in callbacks:
        for fun in _functions(callback):
            remember(fun)
    for _, _, prior in apps:
        for task in prior.values():
            remember(getattr(task, "run", None))
    saved_callbacks = {c for c in callbacks if owned_callback(c)}
    current, default = state._tls.current_app, state.default_app
    try:
        callbacks.difference_update(saved_callbacks)
        for app, registry, prior in apps:
            for name, task in prior.items():
                if owned(task):
                    del registry[name]
        yield
    finally:
        callbacks.difference_update({c for c in callbacks if owned_callback(c)})
        callbacks.update(saved_callbacks)
        # Include apps created during the run, without finalizing any of them.
        active = {id(app): app for app in state._get_active_apps()}
        active.update({id(app): app for app, _, _ in apps})
        for app in active.values():
            registry = app._tasks
            touched = {name for name, task in registry.items() if owned(task)}
            for name in touched:
                del registry[name]
            for old_app, old_registry, prior in apps:
                if app is old_app:
                    for name, task in prior.items():
                        if owned(task) or name in touched:
                            old_registry[name] = task
                    break
        state._tls.current_app, state.default_app = current, default
