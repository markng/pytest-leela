"""Independent stdlib-only reductions; no copied benchmark fixtures."""

import json
import textwrap

import pytest


def describe_execution_context_conformance():
    @pytest.mark.parametrize("context", ["session_fixture", "nested_class", "property_setter"])
    def it_applies_mutants_and_recomputes_the_asserted_value(pytester, context):
        sources = {
            "session_fixture": """
                def compute(number: int):
                    return number + 2
            """,
            "nested_class": """
                class Container:
                    class Calculator:
                        def compute(self, number: int):
                            return number + 2
            """,
            "property_setter": """
                class Calculator:
                    @property
                    def value(self):
                        return self._value

                    @value.setter
                    def value(self, number: int):
                        self._value = number + 2
            """,
        }
        setups = {
            "session_fixture": """
                import pytest
                from subject import compute

                @pytest.fixture(scope="session")
                def actual():
                    return compute(5)
            """,
            "nested_class": """
                from subject import Container

                def actual():
                    return Container.Calculator().compute(5)
            """,
            "property_setter": """
                from subject import Calculator

                def actual():
                    calculator = Calculator()
                    calculator.value = 5
                    return calculator.value
            """,
        }
        target = pytester.makepyfile(subject=textwrap.dedent(sources[context]))
        original = target.read_text()
        pytester.makefile(".toml", pyproject='[tool.pytest-leela]\noperators = ["arithmetic"]')
        # Session fixtures must be recomputed, not reuse the original value.
        signature = "actual" if context == "session_fixture" else ""
        expression = "actual" if context == "session_fixture" else "actual()"
        pytester.makepyfile(test_subject=textwrap.dedent(setups[context]) + f'''
import json
from pathlib import Path


def describe_computation():
    def it_checks_the_value({signature}):
        value = {expression}
        with Path("observed.jsonl").open("a") as stream:
            stream.write(json.dumps(value) + "\\n")
        assert value == 7
''')
        clean = pytester.runpytest_subprocess("-q")
        clean.assert_outcomes(passed=1)
        assert clean.ret == pytest.ExitCode.OK
        log = pytester.path / "observed.jsonl"
        assert json.loads(log.read_text()) == 7
        log.unlink()

        result = pytester.runpytest_subprocess(
            "-q", "--leela", "--target", "subject.py",
        )
        assert result.ret == pytest.ExitCode.OK
        result.assert_outcomes(passed=1)
        result.stdout.fnmatch_lines(["*Overall: 3/3 killed (100.0%)*"])
        observed = [json.loads(row) for row in log.read_text().splitlines()]
        # Integer Add -> Sub, Mult, FloorDiv: 3, 10, 2.
        # Allow causal confirmation reruns, but no unexpected oracle values.
        assert observed[0] == 7
        assert set(observed) == {7, 3, 10, 2}
        assert target.read_text() == original
