import json
from collections import Counter

import pytest

from experiments.ordering.balamut import replay


def row(i, status="killed", **extra):
    return {
        "index": i,
        "id": str(i),
        "aid": str(i),
        "operator": "Compare:Lt->LtE",
        "line": i,
        "path": "subject.py",
        "coverage": 2,
        "changed": False,
        "seconds": 2,
        "witness": False,
        "pre": None,
        "status": status,
        **extra,
    }


def describe_balamut_ordering():
    def it_charges_duplicate_executions_and_counts_the_first_distinct_discovery(
        monkeypatch,
    ):
        monkeypatch.setattr(replay.time, "perf_counter", lambda: 0)
        rows = [
            row(7, "survived"),
            row(8, "survived", aid="7"),
            row(9, "unresolved"),
            row(10, "survived", witness=True, pre="yes"),
        ]
        result = replay.replay(
            {"bug": "test", "rows": rows}, "baseline", [{"id": "7", "y": 1}], 17
        )
        assert result["total"] == 8
        assert result["sFirst"] == result["s50pct"] == 2
        assert result["sAUC"] == 0.375
        assert result["wFirst"] == result["preFirst"] == result["newFirst"] == 8
        assert result["pre3s"] == 1

    def it_isolates_history_by_project_and_strict_commit_time(monkeypatch):
        monkeypatch.setattr(replay, "METHODS", ["cheap"])
        cases = [
            {"bug": str(n), "project": p, "date": d, "rows": [row(1, "survived")]}
            for n, (p, d) in enumerate([("x", 4), ("y", 3), ("x", 2), ("x", 2)])
        ]
        assert [("newFirst" in r) for r in replay.simulate(cases)] == [
            True,
            True,
            True,
            False,
        ]

    def it_promotes_neighbours_only_after_verified_survival():
        case = {"bug": "test", "rows": [row(1), row(20), row(2)]}
        assert replay.replay(case, "adaptive", [], 17)["order"] == [1, 20, 2]
        case["rows"][0]["status"] = "survived"
        assert replay.replay(case, "adaptive", [], 17)["order"] == [1, 2, 20]

    def it_does_not_turn_missing_evidence_into_a_kill():
        assert (
            list(replay.simulate([{"date": 1, "rows": [row(1), row(2, "gated_out")]}]))
            == []
        )

    @pytest.mark.parametrize("name", ["published", "current"])
    def it_preserves_the_full_inventory_in_every_recorded_permutation(name):
        cases = replay.load(name)
        assert len(cases) == 325
        expected = {
            c["bug"]: sorted(r["index"] for r in c["rows"])
            for c in cases
            if all(
                r.get("coverage") is not None
                and r["status"] not in {"unjudged", "gated_out"}
                for r in c["rows"]
            )
        }
        counts = Counter()
        for r in replay.load(name + "-runs"):
            assert sorted(r["order"]) == expected[r["bug"]]
            counts[r["bug"], r["method"]] += 1
        assert counts == {
            (bug, m): 30 if m == "random" else 1
            for bug in expected
            for m in replay.METHODS
        }
        assert (
            sum(map(len, expected.values()))
            == {"published": 7444, "current": 8283}[name]
        )
        assert len(expected) == 325
        assert all(len(indexes) == len(set(indexes)) for indexes in expected.values())

    def it_never_supplies_current_outcomes_to_static_or_trained_rankers():
        rows = [row(9), row(10, changed=True), row(2, coverage=0)]
        case = {"bug": "test", "rows": rows}
        changed = dict(
            case,
            rows=[
                dict(r, seconds=300, status="survived", witness=True, pre="yes")
                for r in rows
            ],
        )
        for method in replay.METHODS:
            if method != "adaptive":
                assert (
                    replay.replay(case, method, [], 17)["order"]
                    == replay.replay(changed, method, [], 17)["order"]
                )

    def it_cross_checks_overlapping_edits_without_reusing_labels_across_fixes():
        def indexed(name):
            return {
                (c["bug"], r["aid"]): (r["status"], r["witness"])
                for c in replay.load(name)
                for r in c["rows"]
            }

        old = indexed("published")
        current = indexed("current")
        common = old.keys() & current.keys()
        assert common
        assert all(old[k] == current[k] for k in common)

    def it_checks_fresh_oracle_verdicts_and_regression_failures_by_native_id():
        paths = list((replay.DATA / "live").glob("*-baseline.json"))
        assert len(paths) == 4
        for path in paths:

            def outcomes(file):
                rows = json.loads(file.read_text())["events"]
                assert all(r["status"] == r["recorded"] for r in rows)
                assert len({r["index"] for r in rows}) == len(rows)
                return {
                    r["index"]: (r["aid"], r["status"], r.get("fix_red")) for r in rows
                }

            assert outcomes(path) == outcomes(
                path.with_name(path.name.replace("-baseline", "-change-sparse"))
            )
