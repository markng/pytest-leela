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
from pathlib import Path

from pytest_leela.models import Mutant

VERSION = 1
MAX_HINTS = 2048
MAX_BYTES = 1024 * 1024


def mutation_fingerprint(mutant: Mutant, source: str, root: Path) -> str | None:
    """Conservative whole-file AST identity, independent of IDs/checkout path."""
    point = mutant.point
    try:
        relative = Path(point.file_path).resolve().relative_to(root.resolve()).as_posix()
        structure = ast.dump(ast.parse(source), include_attributes=True)
    except (ValueError, SyntaxError, OSError):
        return None
    identity = [relative, structure, point.lineno, point.col_offset,
                point.node_type, point.original_op, mutant.replacement_op]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode()).hexdigest()


class OrderHints:
    def __init__(self, path: Path, root: Path) -> None:
        self.path = path
        self.root = root
        self.entries: dict[str, str] = {}
        self.writable = False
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
