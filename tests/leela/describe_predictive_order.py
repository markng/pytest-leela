import json
from unittest.mock import patch

import pytest

from experiments.ordering import llm
from experiments.ordering.bench import load
from experiments.ordering.rank import HISTORY, STATIC, adapt, labelled, rank
from pytest_leela.engine import Engine, checked_order
from pytest_leela.models import CoverageMap, MutantResult


def describe_predictive_order():
    @pytest.mark.parametrize("bad", [[1], [1, 1], [1, 3], [True, 0], [-1, 1]])
    def it_rejects_broken_permutations(bad):
        assert checked_order([0, 1], bad) == [0, 1]

    def it_keeps_selectors_and_only_promotes_after_verified_survival(tmp_path):
        target = tmp_path / "sample.py"
        target.write_text("def f(x: int):\n    a=x+1\n    return a*2\n")
        coverage = CoverageMap()
        coverage.add(str(target), 2, "a")
        coverage.add(str(target), 3, "b")
        seen = []

        def execute(m, *args, **kwargs):
            assert kwargs["test_ids"] == (["a"] if m.point.lineno == 2 else ["b"])
            assert kwargs["optimize_order"]
            seen.append(m.mutant_id)
            return MutantResult(
                m, len(seen) > 1, 1, "<timeout>" if len(seen) > 1 else None, 0
            )

        with (
            patch.object(Engine, "_check_baseline") as clean,
            patch("pytest_leela.engine.run_tests_for_mutant", execute),
        ):

            def schedule(mutants, selectors, coverage):
                clean.assert_called_once()
                return list(reversed(range(len(mutants))))

            promotions = []

            def promote(i, remaining):
                promotions.append(i)
                return list(reversed(remaining))

            run = Engine().run(
                [str(target)],
                pre_coverage_map=coverage,
                optimize_order=True,
                schedule=schedule,
                promote=promote,
            )
        assert len(seen) > 2
        assert seen == [run.mutants_tested - 1, *range(run.mutants_tested - 1)]
        assert promotions == seen[:1]

    def it_permutates_all_strategies_with_stable_ties():
        rows = load("python-slugify-pilot")["rows"]
        history = labelled(load("python-slugify-history"))
        for strategy in (
            *STATIC,
            *HISTORY,
            "learned",
            "adaptive",
            "cost",
            "random",
            "combined",
            "static",
            "history",
            "hybrid",
            "llm",
        ):
            order = rank(rows, strategy, history, {"scores": {}})
            assert sorted(order) == list(range(len(rows)))
            assert rank(rows, strategy, history, {"scores": {}}) == order
            assert sorted(adapt(rows, order[0], order[1:])) == sorted(order[1:])
        assert rank(rows, "known", [], {}) == list(range(len(rows)))


def describe_advisory_llm():
    def it_ignores_invalid_values_and_unknown_and_duplicate_ids():
        records = [
            dict(id=k, score=v)
            for k, v in [
                ("a", 0.2),
                ("a", 1),
                ("b", False),
                ("b", float("nan")),
                ("c", 2),
                ("d", 0.5),
                ([], 1),
            ]
        ]
        assert llm.validate(records, {"a", "b", "c"}) == {"a": 0.2}

    @pytest.mark.parametrize(
        "response", [TimeoutError(), {}, {"choices": [{"message": {"content": "???"}}]}]
    )
    def it_runs_every_mutant_after_provider_failure(response, tmp_path, monkeypatch):
        rows = load("python-slugify-pilot")["rows"][:4]
        configure(tmp_path, monkeypatch)
        with (
            patch.object(llm, "chat", side_effect=[response]),
            patch.object(llm, "request", return_value={}),
        ):
            meta = {}
            assert rank(rows, "llm", [], meta) == list(range(4))
            assert not meta["scores"]

    def it_appends_missing_ids_and_reuses_only_complete_hints(tmp_path, monkeypatch):
        configure(tmp_path, monkeypatch)
        rows = load("python-slugify-pilot")["rows"][:4]

        def reply(items):
            return {
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                "choices": [{"message": {"content": json.dumps(items)}}],
            }

        records = [dict(id=r["id"][:8], score=i / 4) for i, r in enumerate(rows)]
        with (
            patch.object(llm, "request", return_value={}),
            patch.object(
                llm, "chat", side_effect=[reply(records[-1:]), reply(records)]
            ) as client,
        ):
            assert rank(rows, "llm", [], {}) == [3, 0, 1, 2]
            for _ in range(2):
                assert rank(rows, "llm", [], {}) == [3, 2, 1, 0]
            assert client.call_count == 2


def configure(tmp_path, monkeypatch):
    for k, v in dict(
        ENDPOINT="http://localhost",
        MODEL="fake",
        GROUP="module",
        SEND_CODE="yes",
        CACHE=str(tmp_path),
    ).items():
        monkeypatch.setenv("ORDER_" + k, v)
