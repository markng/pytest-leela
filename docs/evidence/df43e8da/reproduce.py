"""Usage: python reproduce.py PYTHON OUTPUT [--local-import].

PYTHON needs pytest-leela and pytest-describe; OUTPUT must not exist.
Each serial/cold run uses a separate directory and fresh interpreter.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("python", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("--local-import", action="store_true")
args = parser.parse_args()
python = args.python.absolute()
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)
fixture = out / "serial"
shutil.copytree(HERE / "fixture", fixture,
                ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
if args.local_import:
    test = fixture / "test_calc.py"
    source = test.read_text().replace("from calc import increase, double, positive\n", "")
    source = source.replace("    def describe_nested():\n", "    def describe_nested():\n        from calc import increase, double, positive\n")
    source = source.replace("from calc import increase, double, positive",
                            "from calc import increase as _increase, double as _double, positive as _positive")
    for name in ("increase", "double", "positive"):
        source = source.replace(f"{name}(value)", f"_{name}(value)")
    test.write_text(source)


def run(cwd, command, name):
    result = subprocess.run([str(python), *command], cwd=cwd, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    (cwd / f"{name}.log").write_text(result.stdout)
    return result.returncode


collection_exit = run(fixture, ["-m", "pytest", "--collect-only", "-q"], "collection")
clean_exit = run(fixture, ["-m", "pytest", "-q"], "clean")
serial_exit = run(fixture, [str(HERE / "observe.py"), "observations.json"], "serial")
native = out / "native"
shutil.copytree(fixture, native, ignore=shutil.ignore_patterns(
    "*.log", "*.json", "*.jsonl", "__pycache__", ".pytest_cache"))
native_exit = run(native, ["-m", "pytest", "-q", "--leela", "--target=calc.py",
                           "--leela-jsonl=events.jsonl"], "serial")
native_events = [json.loads(line) for line in (native / "events.jsonl").read_text().splitlines()]
observed = json.loads((fixture / "observations.json").read_text())
summary = {"versions": observed["versions"], "local_import": args.local_import,
           "collection_exit": collection_exit, "clean_exit": clean_exit,
           "serial_exit": serial_exit, "native_exit": native_exit, "collected": observed["collection"], "mutants": []}
# Use the installed AST applier, not its runner/import hook. Ordinary pytest
# then reads the on-disk source in a new interpreter for each replay.
materializer = '''import ast, json, pathlib, sys
from pytest_leela.models import MutationPoint, Mutant
from pytest_leela.import_hook import apply_mutation
spec = json.loads(pathlib.Path(sys.argv[1]).read_text())
point = MutationPoint(**spec.pop("point"))
source = pathlib.Path("calc.py").read_text()
tree, applied = apply_mutation(source, Mutant(point=point, **spec))
assert applied
pathlib.Path("calc.py").write_text(ast.unparse(tree) + "\\n")
'''
for selection, result in zip(observed["selections"], observed["results"], strict=True):
    mutant = selection["mutant"]
    cold = out / f"cold-{mutant['mutant_id']}"
    cold.mkdir()
    for name in ("calc.py", "test_calc.py", "pytest.ini"):
        shutil.copyfile(fixture / name, cold / name)
    (cold / "mutant.json").write_text(json.dumps(mutant, indent=2) + "\n")
    assert run(cold, ["-c", materializer, "mutant.json"], "materialize") == 0
    mutated = (cold / "calc.py").read_bytes()
    selected_exit = run(cold, ["-m", "pytest", "-q", "-p", "no:leela", "--tb=short",
                              *selection["selected"]], "selected")
    shutil.rmtree(cold / "__pycache__", ignore_errors=True)
    shutil.rmtree(cold / ".pytest_cache", ignore_errors=True)
    full_exit = run(cold, ["-m", "pytest", "-q", "-p", "no:leela", "--tb=short"], "full")
    for name in ("selected", "full"):
        log = (cold / f"{name}.log").read_text()
        assert "failed" in log and "E   assert" in log and "ERROR" not in log
    summary["mutants"].append({"id": mutant["mutant_id"], "serial": result["status"],
                               "selected": selection["selected"],
                               "covering": selection["covering"],
                               "executed": result["test_ids_run"],
                               "cold_selected_exit": selected_exit,
                               "cold_full_exit": full_exit,
                               "materialized_sha256": hashlib.sha256(mutated).hexdigest()})
(out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
assert collection_exit == clean_exit == serial_exit == native_exit == 0
assert [(e["mutant_id"], e["verdict"]) for e in native_events] == [
    (r["mutant"]["mutant_id"], r["status"]) for r in observed["results"]]
assert len(observed["collection"][0]) == 17
assert summary["mutants"]
assert all(m["serial"] == "killed" and m["cold_selected_exit"] == m["cold_full_exit"] == 1
           for m in summary["mutants"])
print(f"{out}: 17 collected; {len(summary['mutants'])} serial/cold kills agree")
