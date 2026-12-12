"""Run exact independent replays from repo root with locked dev Python.

Not a gate replacement. Sources are restored byte-for-byte after each replay.
"""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.import_hook import apply_mutation
from pytest_leela.models import Mutant

# Match recorded AST expressions, not historical line numbers: main can move code.
CASES = [
    ("mcp_status", 22, "Return", "expr", "None"),
    ("mcp_status", 85, "Compare", "In", "NotIn"),
    ("mcp_status", 97, "BoolOp", "Or", "And"),
    ("runner", 916, "BoolOp", "And", "Or"),
    ("runner", 917, "UnaryOp", "Not", "_remove"),
    ("runner", 917, "Compare", "Is", "IsNot"),
    ("shard", 126, "BoolOp", "Or", "And"),
    ("shard", 126, "Compare", "IsNot", "Is"),
]


def main():
    results = []
    receipts = json.loads(Path(__file__).with_name(
        "7d89e4d6-eight-replays.json").read_text())["replays"]
    for module, line, kind, op, replacement in CASES:
        path = Path(f"src/pytest_leela/{module}.py")
        original = path.read_bytes()
        source = original.decode()
        receipt = next(r for r in receipts
                          if (r["module"], r["line"], r["kind"], r["original"])
                          == (module, line, kind, op))
        expression = receipt["expression"]
        coordinates = {(n.lineno, n.col_offset) for n in ast.walk(ast.parse(source))
                       if type(n).__name__ == kind and ast.unparse(n) == expression
                       and n.col_offset == receipt["column"]}
        points = [p for p in find_mutation_points(source, str(path.resolve()),
                                                  f"pytest_leela.{module}")
                  if (p.lineno, p.col_offset) in coordinates
                  and (p.node_type, p.original_op) == (kind, op)]
        assert len(points) == 1, points
        point = points[0]
        node = next(n for n in ast.walk(ast.parse(source))
                    if type(n).__name__ == kind and
                    (n.lineno, n.col_offset) == (point.lineno, point.col_offset))
        mutated, applied = apply_mutation(source, Mutant(point, replacement, 0))
        assert applied
        test = ("tests/leela/describe_mcp.py" if module == "mcp_status"
                else "tests/leela/describe_assertion_evidence.py")
        selection = ("status_missing_and_exited_inputs" if module == "mcp_status"
                     else f"{module}_assertion_evidence")
        try:
            path.write_text(ast.unparse(mutated) + "\n")
            with tempfile.TemporaryDirectory() as directory:
                report = Path(directory) / "results.xml"
                run = subprocess.run([
                    sys.executable, "-B", "-m", "pytest", "-q", test,
                    "-k", selection, f"--junitxml={report}",
                ], capture_output=True, text=True)
                root = ET.parse(report).getroot()
                failures = root.findall(".//testcase/failure")
                errors = root.findall(".//testcase/error")
                results.append(dict(
                    module=module, line=point.lineno, historical_line=line, column=point.col_offset,
                    kind=kind, original=op, replacement=replacement,
                    expression=ast.unparse(node),
                    original_sha256=hashlib.sha256(original).hexdigest(),
                    exit_code=run.returncode, failures=len(failures), errors=len(errors),
                    summary=run.stdout.strip().splitlines()[-1],
                ))
                assert run.returncode == 1 and failures and not errors, run.stdout + run.stderr
                assert any("AssertionError" in (f.text or "") or
                           "DID NOT RAISE" in (f.text or "") for f in failures), run.stdout
        finally:
            path.write_bytes(original)
            for cache in path.parent.glob(f"__pycache__/{module}.*.pyc"):
                cache.unlink()
            assert path.read_bytes() == original
    print(json.dumps({"replays": results, "restored": True}, indent=2))


if __name__ == "__main__":
    main()
