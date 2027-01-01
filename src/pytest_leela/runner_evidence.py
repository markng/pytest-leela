"""Opt-in scoped runner sidecar; never changes public result JSONL."""
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict
import json
from typing import Any, TextIO

from pytest_leela.models import Mutant
from pytest_leela.mutant_events import MutantEventsError, open_mutant_events

_stream: ContextVar[TextIO | None] = ContextVar("leela_evidence", default=None)
_occurrence: ContextVar[dict[str, Any] | None] = ContextVar("leela_occurrence", default=None)


@contextmanager
def evidence_stream(path: str | None) -> Generator[None]:
    with open_mutant_events(path) as stream:
        token = _stream.set(stream)
        try:
            yield
        finally:
            _stream.reset(token)


@contextmanager
def occurrence_scope(mutant: Mutant) -> Generator[None]:
    if _stream.get() is None:
        yield
        return
    token = _occurrence.set({"identity": asdict(mutant), "attempt": 0})
    try:
        yield
    finally:
        _occurrence.reset(token)


def enabled() -> bool:
    return _stream.get() is not None


def write_attempt(session: Any) -> None:
    stream = _stream.get()
    if stream is None:
        return
    occurrence = _occurrence.get()
    if occurrence is not None:
        occurrence["attempt"] += 1
    collector = session.collector
    record = {
        "schema": 1, "kind": "leela-runner-attempt",
        "occurrence": occurrence["identity"] if occurrence else None,
        "attempt": occurrence["attempt"] if occurrence else 0,
        "mutated": session.finder is not None,
        "selected_test_ids": session.test_ids,
        "collected_test_ids": collector.collected_ids,
        "last_nodeid": collector.last_nodeid, "phase": collector.phase,
        "first_killer": collector.failed[0] if collector.failed else None,
        "deadline_seconds": session.timeout_seconds,
        "watchdog": session.watchdog,
        "runner_thread_id": session.runner_thread_id,
        "runner_thread_is_main": session.runner_thread_is_main,
        "timed_out": session.timed_out.is_set(),
        "deadline_snapshot": session.deadline_snapshot,
        "exit_code": int(session.exit_code), "crash": session.crash,
        "elapsed_seconds": session.elapsed,
    }
    try:
        stream.write(json.dumps(record, allow_nan=False) + "\n")
        stream.flush()
    except OSError as exc:
        raise MutantEventsError(f"could not write runner evidence: {exc}") from exc
