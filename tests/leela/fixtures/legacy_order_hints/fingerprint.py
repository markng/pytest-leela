"""Frozen no-span fingerprint algorithm from 8f44655, independent of production.

Keep AST serialization native to the executing interpreter, as legacy Leela did.
"""
from __future__ import annotations

import ast
import hashlib
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

from pytest_leela.models import Mutant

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
    return _digest([relative, location, point.col_offset, point.node_type,
                    point.original_op, mutant.replacement_op])


