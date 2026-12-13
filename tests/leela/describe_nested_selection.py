"""Public negative characterization: three leaf functions are 17 pytest items."""
import json
from pathlib import Path
import shutil
import sys


EVIDENCE = Path(__file__).resolve().parents[2] / "docs/evidence/df43e8da"


def describe_nested_parameterized_selection():
    def it_does_not_collapse_examples_to_three_leaf_functions(pytester):
        for name in ("calc.py", "test_calc.py", "pytest.ini"):
            shutil.copyfile(EVIDENCE / "fixture" / name, pytester.path / name)
        result = pytester.run(
            sys.executable, str(EVIDENCE / "observe.py"), "observations.json",
            timeout=30,
        )
        assert result.ret == 0
        evidence = json.loads((pytester.path / "observations.json").read_text())
        collected, = evidence["collection"]
        assert len(collected) == 17
        assert len(evidence["results"]) == len(evidence["selections"]) == 10
        for selection, verdict in zip(evidence["selections"], evidence["results"], strict=True):
            mutant = selection["mutant"]
            leaf = {2: "it_increases", 6: "it_doubles", 10: "it_checks_sign"}[
                mutant["point"]["lineno"]
            ]
            expected = sorted(nodeid for nodeid in collected if f"::{leaf}[" in nodeid)
            assert selection["selected"] == selection["covering"] == expected
            assert verdict["status"] == "killed"
            assert verdict["tests_run"] > 0
            assert set(verdict["test_ids_run"]) <= set(expected)
            assert verdict["killing_test"] in expected


def describe_nested_import_configuration():
    def it_requires_private_aliases_for_non_example_functions(pytester):
        pytester.makeini("")
        # Public imported production functions become unintended examples.
        # This invalid clean baseline is not evidence of mutation kills.
        pytester.makepyfile(calc='def increase(value):\n    return value + 1\n')
        test = pytester.makepyfile(test_calc='''
            def describe_outer():
                def describe_nested():
                    from calc import increase

                    def it_increases():
                        assert increase(1) == 2
        ''')
        invalid = pytester.runpytest_subprocess("-q", "-p", "no:leela")
        invalid.assert_outcomes(passed=1, errors=1)
        assert "fixture 'value' not found" in invalid.stdout.str()

        test.write_text(test.read_text().replace(
            "from calc import increase", "from calc import increase as _increase"
        ).replace("assert increase(1)", "assert _increase(1)"))
        collection = pytester.runpytest_subprocess("--collect-only", "-q", f"--rootdir={pytester.path}")
        assert collection.ret == 0
        collection.stdout.fnmatch_lines([
            "test_calc.py::describe_outer::describe_nested::it_increases",
            "1 test collected*",
        ])
        corrected = pytester.runpytest_subprocess("-q", "-p", "no:leela")
        corrected.assert_outcomes(passed=1)
