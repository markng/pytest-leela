"""Warm-cache selection, distinct from the runner's cache-eviction oracle."""

import json
from pathlib import Path
import sys
import types

import pytest

from pytest_leela.coverage_tracker import CoveragePlugin


FIXTURE = Path(__file__).parents[1] / "fixtures" / "cf_cached"


def describe_cached_selection():
    @pytest.mark.parametrize("optimize", [False, True], ids=["standard", "fast-first"])
    def it_kills_the_cached_literal_through_the_entry_point(pytester, optimize):
        source = (FIXTURE / "rates.py.txt").read_text()
        target = pytester.makepyfile(rates=source)
        target.write_text(source)
        # Preserve assertions and order from the reviewed input, adapting only
        # import/layout and pytest naming to the contributor convention.
        tests = (FIXTURE / "test_rates.py.txt").read_text().replace(
            "from cf_cached.rates", "from rates"
        )
        header, body = tests.split("\n\n", 1)
        tests = header + "\n\ndef describe_rates():\n" + "\n".join(
            "    " + line if line else "" for line in body.replace(
                "def test_", "def it_"
            ).splitlines()
        )
        pytester.makepyfile(test_rates=tests)
        pytester.makeini("[pytest]")
        clean = pytester.runpytest_subprocess("-q")
        clean.assert_outcomes(passed=2)
        flags = ["--leela-optimize-order"] if optimize else []
        result = pytester.runpytest_subprocess(
            "-q", "--leela", "--target", "rates.py",
            "--leela-jsonl", "events.jsonl", *flags,
        )
        result.assert_outcomes(passed=2)
        assert result.ret == pytest.ExitCode.OK
        events = [json.loads(row) for row in (pytester.path / "events.jsonl").read_text().splitlines()]
        assert [(e["mutant_id"], e["verdict"]) for e in events] == [
            (0, "killed"), (1, "killed"), (2, "killed"), (3, "killed")
        ]
        assert events[0]["original_op"] == "int_literal"
        assert events[0]["replacement_op"] == "negate"
        assert target.read_text() == source

        # Independent fresh materialization, without Leela's selection/runner.
        target.write_text(source.replace("return 10", "return -10"))
        witness = pytester.runpytest_subprocess("-q", "-k", "it_price")
        witness.assert_outcomes(failed=1, deselected=1)
        witness.stdout.fnmatch_lines(["*assert -20 == 20*"])

    def it_adds_only_the_hit_body_and_leaves_caches_untouched(tmp_path, monkeypatch):
        target = str(tmp_path / "cached_selection_subject.py")
        module = types.ModuleType("cached_selection_subject")
        module.__file__ = target
        exec(compile('''from functools import lru_cache
@lru_cache(maxsize=None)
def rate():
    return 10
@lru_cache(maxsize=None)
def unrelated():
    return 99
''', target, "exec"), module.__dict__)
        monkeypatch.setitem(sys.modules, module.__name__, module)
        assert module.rate() == 10
        assert module.unrelated() == 99
        before_other = module.unrelated.cache_info()
        plugin = CoveragePlugin({target})
        item = types.SimpleNamespace(nodeid="cached")
        plugin.pytest_runtest_setup(item)
        assert module.rate() == 10  # warm hit, no body frame
        assert (target, 4) not in plugin.tracer.lines_hit
        plugin.pytest_runtest_teardown(item, None)
        assert plugin.coverage_map.tests_for(target, 4) == {"cached"}
        assert plugin.coverage_map.tests_for(target, 7) == set()
        assert module.rate.cache_info().hits == 1
        assert module.rate.cache_info().currsize == 1
        assert module.unrelated.cache_info() == before_other
