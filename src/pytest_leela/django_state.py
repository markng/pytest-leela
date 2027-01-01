"""Transactional refresh of model-signal receivers in reloaded project modules.

Django is optional. Only inspect already-loaded model signals; never run
AppConfig.ready() again or pin receiver bodies against mutation.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import importlib
import sys
import types
from typing import Any
import weakref

import pytest


def _receiver(entry: Any) -> Any:
    receiver = entry[1]
    return receiver() if isinstance(receiver, weakref.ReferenceType) else receiver


class _ReloadSignalModules:
    def __init__(self, names: list[str]) -> None:
        self.names = names

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection(self) -> None:
        # AppConfig.ready() is one-shot. Replay registration modules, not app
        # startup, even when tests only import models. The finder is active.
        for name in self.names:
            importlib.import_module(name)


@contextmanager
def refresh_django_signals(
    module_names: frozenset[str], contains: Callable[[str], bool],
) -> Iterator[Any]:
    signals: Any = sys.modules.get("django.db.models.signals")
    dispatch: Any = sys.modules.get("django.dispatch")
    if signals is None or dispatch is None:
        yield None
        return
    reload_names = set(module_names)
    snapshots: list[tuple[Any, list[tuple[int, Any]]]] = []
    keepalive: list[Any] = []
    replay: list[str] = []

    def owned(receiver: Any) -> bool:
        if isinstance(receiver, types.MethodType):
            receiver = receiver.__func__
        if not isinstance(receiver, types.FunctionType):
            return False
        name = receiver.__module__
        if name not in sys.modules and contains(receiver.__code__.co_filename):
            reload_names.add(name)
        return name in reload_names

    for signal in vars(signals).values():
        if not isinstance(signal, dispatch.Signal):
            continue
        with signal.lock:
            signal._clear_dead_receivers()
            saved = []
            for index, entry in enumerate(signal.receivers):
                receiver = _receiver(entry)
                if owned(receiver):
                    saved.append((index, entry))
                    keepalive.append(receiver)
                    name = receiver.__module__
                    if name not in replay:
                        replay.append(name)
            snapshots.append((signal, saved))
    try:
        for signal, saved in snapshots:
            with signal.lock:
                signal.receivers = [e for e in signal.receivers if not owned(_receiver(e))]
                signal.sender_receivers_cache.clear()
        yield _ReloadSignalModules(replay) if replay else None
    finally:
        for signal, saved in snapshots:
            with signal.lock:
                signal.receivers = [e for e in signal.receivers if not owned(_receiver(e))]
                for index, entry in saved:
                    signal.receivers.insert(index, entry)
                signal.sender_receivers_cache.clear()
