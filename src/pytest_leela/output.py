"""Terminal reporter and structured output for mutation testing results."""

from __future__ import annotations

import json
import os

from pytest_leela.models import MutantResult, RunResult


def _op_display(original: str, replacement: str) -> str:
    """Create a human-readable mutation description."""
    op_symbols: dict[str, str] = {
        "Add": "+",
        "Sub": "-",
        "Mult": "*",
        "Div": "/",
        "FloorDiv": "//",
        "Mod": "%",
        "Pow": "**",
        "Eq": "==",
        "NotEq": "!=",
        "Lt": "<",
        "LtE": "<=",
        "Gt": ">",
        "GtE": ">=",
        "Is": "is",
        "IsNot": "is not",
        "In": "in",
        "NotIn": "not in",
        "And": "and",
        "Or": "or",
        "USub": "-",
        "UAdd": "+",
        "Not": "not",
    }

    orig_sym = op_symbols.get(original, original)
    repl_sym = op_symbols.get(replacement, replacement)

    # Special return mutations
    if replacement in ("negate", "negate_expr"):
        return f"return x \u2192 return -x"
    if replacement == "remove_negation":
        return f"return -x \u2192 return x"
    if replacement == "empty_str":
        return f'return "..." \u2192 return ""'
    if replacement in ("True", "False", "None") and original in (
        "True",
        "False",
        "None",
        "expr",
    ):
        return f"return {original} \u2192 return {replacement}"
    if replacement == "_remove":
        return f"{orig_sym} x \u2192 x"

    return f"{orig_sym} \u2192 {repl_sym}"


def _pct(killed: int, total: int) -> float:
    """Calculate kill percentage, defaulting to 100% when no mutants exist."""
    return killed / total * 100 if total > 0 else 100.0


def reporting_counts(results: list[MutantResult]) -> dict[str, int]:
    """Disjoint display counts, independent of historical admission/scoring."""
    return {
        status: sum(r.reporting_status == status for r in results)
        for status in ("killed", "survived", "timeout", "error")
    }


def reporting_score(counts: dict[str, int]) -> float:
    scored = counts["killed"] + counts["survived"]
    return counts["killed"] / scored * 100 if scored else 0.0


def format_terminal_report(result: RunResult) -> str:
    """Format a terminal-friendly mutation testing report."""
    lines: list[str] = []

    lines.append("")
    lines.append("=" * 70)
    lines.append("leela mutation testing")
    lines.append("=" * 70)

    # Zero-mutant warning when --diff is active but no mutants were generated.
    # This guards against the hollow-pass failure mode where an empty working-
    # tree diff or a ref mismatch silently yields 0 mutants and exit 0.
    if result.diff_base is not None and result.mutants_tested == 0:
        lines.append(
            f"WARNING: --diff {result.diff_base!r} produced 0 mutants. "
            "No changed lines matched any mutation point — the diff may be "
            "empty, the ref may be wrong, or all changed lines are in test "
            "files. Verify with: git diff -U0 "
            f"{result.diff_base!r}"
        )
        lines.append("")

    # Target summary
    n_files = len(result.target_files)
    file_label = "file" if n_files == 1 else "files"
    lines.append(f"Target: {n_files} {file_label}")
    lines.append(
        f"Mutants: {result.total_mutants} candidates, {result.mutants_pruned} pruned by type analysis"
    )
    stats = result.enrichment_stats
    total_enriched = stats.from_annotations + stats.from_assignment_dataflow
    if total_enriched > 0:
        lines.append(
            f"  Type enrichment: {stats.from_annotations} from annotations, "
            f"{stats.from_assignment_dataflow} from assignment dataflow"
        )
    lines.append("")

    # Per-file results
    file_results: dict[str, list[MutantResult]] = {}
    for r in result.results:
        fp = r.mutant.point.file_path
        if fp not in file_results:
            file_results[fp] = []
        file_results[fp].append(r)

    for file_path in sorted(file_results.keys()):
        basename = os.path.basename(file_path)
        file_res = file_results[file_path]

        counts = reporting_counts(file_res)
        killed = counts["killed"]
        errored = [r for r in file_res if r.status == "error"]
        scored = killed + counts["survived"]
        # A file with only errors/deadlines has no display score.
        pct = f"{_pct(killed, scored):.1f}%" if scored else "n/a"

        summary = f"  {basename:<30s} {killed}/{scored} killed ({pct})"
        if errored:
            summary += f", {len(errored)} errors"
        if counts["timeout"]:
            summary += f", {counts['survived']} survived, {counts['timeout']} timeouts"
        lines.append(summary)

        # Show survivors, deadlines and errors
        for r in file_res:
            if r.reporting_status == "killed":
                continue
            m = r.mutant
            desc = _op_display(m.point.original_op, m.replacement_op)
            if r.status == "error":
                lines.extend(
                    [
                        f"    line {m.point.lineno}: {desc:<45s} ERROR",
                        f"      {r.error}",
                    ]
                )
            elif r.reporting_status == "timeout":
                lines.append(f"    line {m.point.lineno}: {desc:<45s} TIMEOUT")
            else:
                lines.append(f"    line {m.point.lineno}: {desc:<45s} SURVIVED")

    lines.append("")

    counts = reporting_counts(result.results)
    scored = counts["killed"] + counts["survived"]
    # Overall summary
    if result.diff_base is not None and result.total_mutants == 0:
        lines.append(f"Overall: N/A (nothing to test) in {result.wall_time_seconds:.1f}s")
    else:
        pct = "n/a" if counts["timeout"] and not scored else f"{reporting_score(counts):.1f}%"
        lines.append(
            f"Overall: {counts['killed']}/{scored} killed "
            f"({pct}) in {result.wall_time_seconds:.1f}s"
        )
    if counts["timeout"]:
        lines.append(
            f"Outcomes: {counts['killed']} killed, {counts['survived']} survived, "
            f"{counts['timeout']} timeouts, {counts['error']} errors"
        )
        lines.append("  Timeouts are excluded from the displayed score (legacy API scoring unchanged)")
    if result.deferred:
        lines.append(
            f"  INCOMPLETE: {len(result.deferred)} deferred/untested fine mutants; "
            "displayed score covers observed outcomes only (not an exhaustive score)"
        )
    if result.errors:
        lines.append(
            f"  {len(result.errors)} mutants errored outside the tests "
            "(crash, usage error, no tests ran, or inconclusive "
            "setup/collection failure) and are excluded from the score"
        )
    if result.mutants_pruned > 0:
        lines.append(
            f"  ({result.total_mutants} candidates, "
            f"{result.mutants_pruned} pruned by type analysis)"
        )
    lines.append("")

    return "\n".join(lines)


def format_json_report(result: RunResult) -> str:
    """Format display outcomes/score as JSON, not the historical API score."""
    counts = reporting_counts(result.results)
    data = {
        "target_files": result.target_files,
        "total_mutants": result.total_mutants,
        "mutants_tested": result.mutants_tested,
        "mutants_pruned": result.mutants_pruned,
        "complete": result.complete,
        "deferred": len(result.deferred),
        "deferred_mutants": [
            {
                "id": m.mutant_id, "file": m.point.file_path,
                "line": m.point.lineno, "column": m.point.col_offset,
                "original": m.point.original_op, "replacement": m.replacement_op,
                "status": "deferred", "reason": "coarse probe survived or was unresolved",
            }
            for m in result.deferred
        ],
        "killed": counts["killed"],
        "timeouts": counts["timeout"],
        "survived": len(result.survived),
        "errors": len(result.errors),
        "mutation_score": round(reporting_score(counts), 2),
        "wall_time_seconds": round(result.wall_time_seconds, 2),
        "survived_mutants": [
            {
                "file": r.mutant.point.file_path,
                "line": r.mutant.point.lineno,
                "original": r.mutant.point.original_op,
                "replacement": r.mutant.replacement_op,
                "description": _op_display(
                    r.mutant.point.original_op, r.mutant.replacement_op
                ),
            }
            for r in result.survived
        ],
        "error_mutants": [
            {
                "file": r.mutant.point.file_path,
                "line": r.mutant.point.lineno,
                "original": r.mutant.point.original_op,
                "replacement": r.mutant.replacement_op,
                "description": _op_display(
                    r.mutant.point.original_op, r.mutant.replacement_op
                ),
                "error": r.error,
            }
            for r in result.errors
        ],
    }
    return json.dumps(data, indent=2)
