"""Bounded advisory hints, never verdicts. Atomic snapshots, last writer wins.

Concurrent writers may lose hints (only a performance cost), never expose partial
JSON. I/O failures degrade to cold ordering. Temporary files are cleaned up.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import tempfile
from collections import Counter
from functools import lru_cache
from pathlib import Path

from pytest_leela.models import Mutant

VERSION = 2
MAX_HINTS = 2048
MAX_BYTES = 1024 * 1024


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=True).encode()).hexdigest()


@lru_cache(maxsize=32)
def _source_fingerprints(
    source: str,
) -> tuple[str, tuple[tuple[tuple[str, ...], int, int, str], ...]]:
    tree = ast.parse(source)
    scopes: list[tuple[tuple[str, ...], int, int, str]] = []
    names: Counter[tuple[str, ...]] = Counter()

    def visit(node: ast.AST, ancestors: tuple[str, ...]) -> None:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            ancestors = (*ancestors, node.name)
            names[ancestors] += 1
            if not isinstance(node, ast.ClassDef) and node.end_lineno is not None:
                scopes.append((ancestors, node.lineno, node.end_lineno,
                               _digest(ast.dump(node, include_attributes=False))))
        for child in ast.iter_child_nodes(node):
            visit(child, ancestors)

    visit(tree, ())
    # Multiple lexical definitions with the same name (e.g. alternatives in
    # an if/else) use the conservative file key instead of sharing a hint.
    independent = tuple(scope for scope in scopes if all(
        names[scope[0][:depth]] == 1 for depth in range(1, len(scope[0]) + 1)
    ))
    return _digest(ast.dump(tree, include_attributes=True)), independent


def mutation_fingerprint(mutant: Mutant, source: str, root: Path) -> str | None:
    """Identify a mutation without tying unchanged functions to sibling edits."""
    point = mutant.point
    try:
        relative = Path(point.file_path).resolve().relative_to(root.resolve()).as_posix()
        file_digest, scopes = _source_fingerprints(source)
    except (ValueError, SyntaxError, OSError, RecursionError):
        return None
    scope = max(
        (entry for entry in scopes if entry[1] <= point.lineno <= entry[2]),
        key=lambda entry: len(entry[0]),
        default=None,
    )
    if scope is None:
        location: object = ["file", file_digest, point.lineno]
    else:
        names, line, _, digest = scope
        location = ["function", names, digest, point.lineno - line]
    identity: list[object] = [relative, location, point.col_offset, point.node_type,
                              point.original_op, mutant.replacement_op]
    # No-span sites retain the exact legacy payload (not two appended nulls).
    # Span-aware sites must never fall back to a potentially conflated old hint.
    if point.end_lineno is not None or point.end_col_offset is not None:
        # Relative end lines retain hints across unrelated preceding edits.
        end_line = None if point.end_lineno is None else point.end_lineno - point.lineno
        identity.extend([end_line, point.end_col_offset])
    return _digest(identity)


class OrderHints:
    def __init__(self, path: Path, root: Path) -> None:
        self.path = path
        self.root = root
        self.entries: dict[str, str] = {}
        self.writable = False
        # Cache.mkdir supplies a Path; never pass an fd-like object to open().
        if not isinstance(path, Path):
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent):
                pass
            if path.exists() and not os.access(path, os.W_OK):
                return
            self.writable = True
            if path.stat().st_size > MAX_BYTES:
                return
            data = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or type(data.get("version")) is not int
                    or data.get("version") != VERSION):
                return
            entries = data.get("hints")
            if not isinstance(entries, dict) or len(entries) > MAX_HINTS:
                return
            if not all(
                isinstance(k, str) and len(k) == 64
                and all(c in "0123456789abcdef" for c in k)
                and isinstance(v, str) and 0 < len(v) <= 4096
                for k, v in entries.items()
            ):
                return
            self.entries = entries
        except (OSError, ValueError, UnicodeError):
            pass

    def get(self, key: str | None, selected: list[str] | None) -> str | None:
        hint = self.entries.get(key) if key is not None else None
        return hint if selected and hint in selected else None

    def record(self, key: str | None, test: str | None) -> None:
        if key is None or not self.writable:
            return
        self.entries.pop(key, None)
        if test is not None and 0 < len(test) <= 4096:
            self.entries[key] = test
        while len(self.entries) > MAX_HINTS:
            del self.entries[next(iter(self.entries))]

    def save(self) -> None:
        if not self.writable:
            return
        temporary: str | None = None
        try:
            while True:
                content = json.dumps({"version": VERSION, "hints": self.entries})
                if len(content.encode()) <= MAX_BYTES or not self.entries:
                    break
                del self.entries[next(iter(self.entries))]
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, delete=False,
            ) as stream:
                temporary = stream.name
                stream.write(content)
            os.replace(temporary, self.path)
        except OSError:
            self.entries.clear()
            self.writable = False
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
