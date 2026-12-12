"""Import identities and real native mutation of package initializer bodies."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest


def describe_package_import_identity():
    @pytest.mark.parametrize("fallback", [False, True])
    @pytest.mark.parametrize(
        ("relative", "expected"),
        [
            ("cf_init_target/__init__.py", "cf_init_target"),
            ("parent/cf_init_target/__init__.py", "parent.cf_init_target"),
            ("__init__.py", "__init__"),
        ],
    )
    def it_resolves_the_initializer_module(tmp_path, monkeypatch, fallback, relative, expected):
        from pytest_leela.engine import _module_name_from_path
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(sys, "path", ["/nonexistent"] if fallback else [str(tmp_path)])
        assert _module_name_from_path(str(tmp_path / relative)) == expected


@pytest.mark.parametrize("layout", ["package", "nested", "standalone_init"])
def test_native_initializer_body_is_killed(tmp_path, layout):
    src = tmp_path / "src"
    name = "parent.cf_init_target" if layout == "nested" else "cf_init_target"
    if layout == "standalone_init":
        name = "__init__"
    target = src / name.replace(".", "/")
    target = (
        target.with_suffix(".py")
        if layout == "standalone_init"
        else target / "__init__.py"
    )
    target.parent.mkdir(parents=True)
    if layout == "nested":
        (src / "parent" / "__init__.py").write_text("")
        # A mutated initializer must remain a package: relative child imports work.
        (target.parent / "child.py").write_text("suffix = 'there'\n")
    source = 'def greet(name):\n    return "hello " + name\n'
    target.write_text(source)
    tests = tmp_path / "tests"
    tests.mkdir()
    extra = f"from {name}.child import suffix\n" if layout == "nested" else ""
    (tests / "test_greet.py").write_text(
        f"import sys\nfrom pathlib import Path\nfrom {name} import greet\n"
        + extra
        + (
            f'assert not hasattr(sys.modules["{name}"], "__path__")\n'
            if layout == "standalone_init"
            else ""
        )
        + "\ndef test_greet():\n"
        + '    actual = greet("there")\n'
        + '    with Path("observed.txt").open("a") as observed:\n'
        + '        observed.write(repr(actual) + "\\n")\n'
        + '    assert actual == "hello there"\n'
    )
    # Use the source checkout in the child too, without an install or autoload.
    checkout_src = Path(__file__).resolve().parents[2] / "src"
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(map(str, [src, checkout_src])),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    report = tmp_path / "leela.html"
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "pytest_leela.plugin",
            "-p",
            "no:cacheprovider",
            "--leela",
            "--target",
            str(target),
            "--leela-html",
            str(report),
            "tests",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    # Prove the body ran and returned the mutation, not merely an import error.
    observed = (tmp_path / "observed.txt").read_text().splitlines()
    assert observed[-1] == "None"
    assert "'hello there'" in observed[:-1]
    data = json.loads(
        re.search(r"window\.LEELA_DATA = (\{.*?\});\n", report.read_text(), re.S)[1]
    )
    (mutant,) = [m for f in data["files"].values() for m in f["mutants"]]
    assert mutant["lineno"] == 2
    assert mutant["replacement"] == "return None"
    assert mutant["status"] == "killed"
    assert mutant["error"] is None
    assert mutant["tests_run"] == 1
    assert mutant["killing_test"]["id"] == "tests/test_greet.py::test_greet"
