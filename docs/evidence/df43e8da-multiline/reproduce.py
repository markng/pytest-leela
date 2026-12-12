"""python reproduce.py /absolute/python NEW_OUTPUT [--optimize]

Synthetic inputs only. Cold replay uses independent literal source, not Leela.
Subprocess logs stay local; publish summary.json only.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
python = str(Path(sys.argv[1]).absolute())
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=False)
args = ["--leela-optimize-order"] if "--optimize" in sys.argv[3:] else []
TRUE = "test_calc.py::describe_choose::describe_keyword::it_accepts_true"
FALSE = "test_calc.py::describe_choose::describe_keyword::it_accepts_false"
EXPECTED = b"def choose(flag):\n    return dict(value='yes')['value']\n"


def fixture(name):
    path = out / name
    shutil.copytree(HERE / "fixture", path)
    return path


def run(path, name, arguments):
    result = subprocess.run([python, *arguments], cwd=path, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    (path / (name + ".log")).write_text(result.stdout)
    return result.returncode, result.stdout


serial = fixture("serial")
assert run(serial, "clean", ["-m", "pytest", "-q", "-p", "no:leela"])[0] == 0
assert run(serial, "observe", [str(HERE / "observe.py"), "observations.json", *args])[0] in (0, 1)
observed = json.loads((serial / "observations.json").read_text())
assert observed["collection"] == [[TRUE, FALSE]]
index, = [i for i, s in enumerate(observed["selections"])
          if s["mutant"]["replacement_op"] == "always_true"]
selection = observed["selections"][index]
result = observed["results"][index]
assert selection["mutation_source"].encode() == EXPECTED
assert selection["coverage"]["4"] == [TRUE]
assert selection["coverage"]["5"] == sorted([TRUE, FALSE])
native = fixture("native")
assert run(native, "native", ["-m", "pytest", "-q", "--leela", "--target=calc.py",
                             "--leela-jsonl=events.jsonl", *args])[0] in (0, 1)
native_events = [json.loads(s) for s in (native / "events.jsonl").read_text().splitlines()]
assert [(e["mutant_id"], e["verdict"]) for e in native_events] == [
    (r["mutant"]["mutant_id"], r["status"]) for r in observed["results"]]
cold = {}
for name, ids in [("selected", selection["selected"]), ("full", [TRUE, FALSE])]:
    path = fixture("cold-" + name)
    (path / "calc.py").write_bytes(EXPECTED)
    code, log = run(path, name, ["-m", "pytest", "-q", "-p", "no:leela", *ids])
    assert code in (0, 1) and "ERROR" not in log
    if code == 1:
        assert "AssertionError" in log or "E       assert" in log
    cold[name] = code
assert cold["full"] == 1
control = fixture("false-only")
test = control / "test_calc.py"
test.write_text(test.read_text().replace('        def it_accepts_true():\n            assert choose(True) == "yes"\n\n', ''))
assert run(control, "observe", [str(HERE / "observe.py"), "observations.json"])[0] in (0, 1)
control_data = json.loads((control / "observations.json").read_text())
control_result, = [r for r in control_data["results"] if r["mutant"]["replacement_op"] == "always_true"]
assert control_result["status"] == "killed"
summary = {"versions": observed["versions"], "python": observed["python"],
           "optimize": bool(args), "collected": observed["collection"][0],
           "coverage": selection["coverage"], "selected": selection["selected"],
           "status": result["status"], "executed": result["test_ids_run"],
           "source": EXPECTED.decode(), "sha256": hashlib.sha256(EXPECTED).hexdigest(),
           "cold_exit": cold, "false_only_status": control_result["status"],
           "native_matches": True}
(out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps(summary, indent=2))
