"""Opt-in structural probes and statement-scoped screening (not subsumption)."""

from __future__ import annotations

import ast
from typing import Literal

from pytest_leela.ast_analysis import _skipped_lines
from pytest_leela.models import Mutant, MutationPoint

CoarseMode = Literal["off", "exhaustive", "screen"]
StatementKey = tuple[str, int, int, int, int]

# Deliberately exclude definitions, imports, declarations, compound headers and
# pass/docstrings. Probe executable leaf statements within nested suites instead.
_REMOVABLE = (
    ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Expr, ast.Return,
    ast.Raise, ast.Assert, ast.Delete, ast.Break, ast.Continue,
)


def statement_key(point: MutationPoint) -> StatementKey:
    return (point.file_path, point.lineno, point.col_offset,
            point.end_lineno or point.lineno, point.end_col_offset or point.col_offset)


def is_coarse(mutant: Mutant) -> bool:
    return mutant.point.node_type in ("CoarseAssign", "Statement")


def contains(statement: MutationPoint, point: MutationPoint) -> bool:
    """Use byte-column AST spans, not physical-line equality or text deletion."""
    return (
        statement.file_path == point.file_path
        and (statement.lineno, statement.col_offset) <= (point.lineno, point.col_offset)
        and (point.end_lineno or point.lineno, point.end_col_offset or point.col_offset)
        <= (statement.end_lineno or statement.lineno, statement.end_col_offset or 0)
    )


def find_coarse_points(source: str, file_path: str, module_name: str) -> list[MutationPoint]:
    """Find leaf statement removal and general initialized assignment probes.

    Annotation-only and literal-None assignments have no RHS probe. All Python
    assignment targets (including chained, destructured, attribute and subscript
    targets) are otherwise eligible. AugAssign only has a removal probe.
    A skip anywhere in a statement protects that complete statement.
    """
    skipped = _skipped_lines(source)
    if 1 in skipped:
        return []
    points: list[MutationPoint] = []
    for node in ast.walk(ast.parse(source, filename=file_path)):
        if not isinstance(node, _REMOVABLE):
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue  # docstrings and inert literal expressions
        if isinstance(node, ast.AnnAssign) and node.value is None:
            continue
        if any(line in skipped for line in range(node.lineno, (node.end_lineno or node.lineno) + 1)):
            continue
        kinds = [("Statement", "statement")]
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and not (
            isinstance(node.value, ast.Constant) and node.value.value is None
        ):
            kinds.append(("CoarseAssign", "assignment"))
        for kind, op in kinds:
            points.append(MutationPoint(
                file_path, module_name, node.lineno, node.col_offset, kind, op, None,
                node.end_lineno, node.end_col_offset,
            ))
    return sorted(points, key=lambda p: (p.lineno, p.col_offset, p.node_type))


def screening_groups(mutants: list[Mutant]) -> dict[int, StatementKey]:
    """Associate fines only with a containing probed leaf statement.

    Semicolon siblings and enclosing control-flow predicates never share a gate.
    Multiline RHS expressions do share their assignment's gate.
    """
    by_line: dict[tuple[str, int], list[MutationPoint]] = {}
    for mutant in mutants:
        statement = mutant.point
        if statement.node_type == "Statement":
            for line in range(statement.lineno, (statement.end_lineno or statement.lineno) + 1):
                by_line.setdefault((statement.file_path, line), []).append(statement)
    groups: dict[int, StatementKey] = {}
    for mutant in mutants:
        point = mutant.point
        for statement in by_line.get((point.file_path, point.lineno), ()):
            if contains(statement, point):
                groups[mutant.mutant_id] = statement_key(statement)
                break
    return groups
