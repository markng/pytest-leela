"""Public synthetic structural probes and honest survivor-first scheduling."""

import ast
import importlib
import json
from unittest.mock import Mock

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.coarse import find_coarse_points, is_coarse, screening_groups
from pytest_leela.html_report import _build_report_data
from pytest_leela.import_hook import apply_mutation
from pytest_leela.models import CoverageMap, Mutant, MutantResult
from pytest_leela.output import format_json_report, format_terminal_report


def _probes(source):
    return [Mutant(p, "rhs_to_none" if p.node_type == "CoarseAssign" else "remove_statement", i)
            for i, p in enumerate(find_coarse_points(source, "subject.py", "subject"))]


def describe_structural_probes():
    @pytest.mark.parametrize("source", [
        "x = rhs()", "x: int = rhs()", "a = b = rhs()",
        "a, b = rhs()", "[a, *b] = rhs()", "box.value = rhs()",
        "box[0] = rhs()", "box.value: int = rhs()",
    ])
    def it_replaces_the_whole_rhs_and_preserves_every_target(source):
        probe, = [m for m in _probes(source) if m.point.node_type == "CoarseAssign"]
        tree, applied = apply_mutation(source, probe)
        assert applied
        original = ast.parse(source)
        original.body[0].value = ast.Constant(value=None)
        assert ast.dump(tree) == ast.dump(original)
        compile(tree, "subject.py", "exec")

    @pytest.mark.parametrize("source", [
        "x: int", "x = None", "a = b = None", "x += rhs()",
        "if (x := rhs()):\n    pass", "import os", "global x", "pass",
        '"docstring"', "def f():\n    pass", "class C:\n    pass",
    ])
    def it_does_not_invent_rhs_probes_for_unsupported_or_noop_forms(source):
        assert not [m for m in _probes(source) if m.point.node_type == "CoarseAssign"]

    @pytest.mark.parametrize("source", [
        "if enabled:\n    side_effect()\nelse:\n    other()",
        "for x in xs:\n    side_effect(x)",
        "while enabled:\n    break",
        "try:\n    side_effect()\nexcept Exception:\n    raise\nfinally:\n    cleanup()",
        "with context():\n    a, b = pair()",
        "async def f():\n    await effect()",
        "def f():\n    return 1",
        "def f():\n    yield 1",
        "a = (\n    1 +\n    2\n); effect()",
        "a = 1 + \\\n    2; effect()",
        "café = 1; effect()",
    ])
    def it_removes_ast_statements_without_breaking_nested_suites_or_siblings(source):
        for probe in _probes(source):
            if probe.point.node_type != "Statement":
                continue
            tree, applied = apply_mutation(source, probe)
            assert applied
            compile(tree, "subject.py", "exec")
            passes = [n for n in ast.walk(tree) if isinstance(n, ast.Pass)]
            assert any(n.lineno == probe.point.lineno and n.col_offset == probe.point.col_offset for n in passes)
            original = ast.parse(source)
            assert len(tree.body) == len(original.body)

    def it_removes_only_one_semicolon_sibling_without_evaluating_it():
        source = "missing(); seen.append(1)"
        probe = _probes(source)[0]
        tree, applied = apply_mutation(source, probe)
        namespace = {"seen": []}
        exec(compile(tree, "subject.py", "exec"), namespace)
        assert applied
        assert namespace["seen"] == [1]
        assert isinstance(tree.body[0], ast.Pass)
        assert isinstance(tree.body[1], ast.Expr)

    def it_does_not_evaluate_the_replaced_initializer_and_destructuring_remains_runtime_checked():
        source = "a = b = missing()"
        probe, = [m for m in _probes(source) if m.point.node_type == "CoarseAssign"]
        tree, applied = apply_mutation(source, probe)
        namespace = {}
        exec(compile(tree, "subject.py", "exec"), namespace)
        assert applied
        assert namespace["a"] is namespace["b"] is None
        source = "a, b = missing()"
        probe, = [m for m in _probes(source) if m.point.node_type == "CoarseAssign"]
        tree, applied = apply_mutation(source, probe)
        assert applied
        with pytest.raises(TypeError, match="unpack"):
            exec(compile(tree, "subject.py", "exec"), {})

    @pytest.mark.parametrize("assignment,target_events", [
        ("box[mark('target')] = initialize()", ["target"]),
        ("box.value = initialize()", ["value"]),
        ("box[mark('first')] = box[mark('second')] = initialize()", ["first", "second"]),
    ])
    def it_preserves_target_effects_for_none_but_removes_them_with_the_statement(assignment, target_events):
        source = (
            "events = []\n"
            "def mark(name):\n    events.append(name)\n    return name\n"
            "def initialize():\n    events.append('initializer')\n    return 7\n"
            "class Box(dict):\n"
            "    def __setattr__(self, name, value):\n"
            "        events.append(name)\n        self[name] = value\n"
            "box = Box()\n"
            "def assign():\n    " + assignment + "\n"
        )
        probes = [p for p in _probes(source) if p.point.lineno == len(source.splitlines())]
        assert {p.point.node_type for p in probes} == {"CoarseAssign", "Statement"}
        for probe in probes:
            tree, applied = apply_mutation(source, probe)
            namespace = {}
            exec(compile(tree, "subject.py", "exec"), namespace)
            namespace["assign"]()
            assert applied
            assert "initializer" not in namespace["events"]
            if probe.point.node_type == "Statement":
                assert namespace["events"] == []
                assert namespace["box"] == {}
            else:
                assert namespace["events"] == target_events
                assert namespace["box"] == dict.fromkeys(target_events)

    def it_preserves_skip_pragmas_including_multiline_statements():
        assert _probes("# leela: skip\nx = 2") == []
        assert _probes("x = (\n  1 + 2 # leela: skip\n)") == []
        assert len(_probes('x = "# leela: skip"')) == 2

    def it_groups_multiline_expressions_but_not_semicolon_siblings_or_headers():
        source = "if a > 0:\n    x = (\n        1 + 2\n    ); y = 3 + 4\n"
        probes = _probes(source)
        fines = [Mutant(p, "Sub", 100 + i) for i, p in enumerate(find_mutation_points(source, "subject.py", "subject")) if p.node_type in ("Compare", "BinOp")]
        groups = screening_groups(probes + fines)
        header, first, sibling = fines
        assert header.mutant_id not in groups
        assert groups[first.mutant_id][1:3] == (2, 4)
        assert groups[first.mutant_id] != groups[sibling.mutant_id]


@pytest.fixture
def synthetic_engine(tmp_path, monkeypatch):
    module = importlib.import_module("pytest_leela.engine")
    monkeypatch.setattr(module, "_clean_process_state", lambda: None)
    monkeypatch.setattr(module, "_prepare_source_bytecode", lambda *_: None)
    monkeypatch.setattr(module, "precompute_user_modules", lambda *_: frozenset())
    monkeypatch.setattr(module.Engine, "_check_baseline", Mock())
    target = tmp_path / "subject.py"
    target.write_text("x = (\n    1 * 0\n); y = 2 + 3\n")
    calls = []
    policy = {"status": "survived", "timeout": False}

    def run(mutant, *args, **kwargs):
        calls.append((mutant, kwargs["test_ids"]))
        coarse_first = is_coarse(mutant) and mutant.point.lineno == 1
        status = policy["status"] if coarse_first else "killed"
        return MutantResult(
            mutant, status == "killed", 1,
            "<timeout>" if coarse_first and policy["timeout"] else ("it_checks" if status == "killed" else None),
            0.001, error="inconclusive" if status == "error" else None,
        )

    monkeypatch.setattr(module, "run_tests_for_mutant", run)
    return target, calls, policy


def describe_survivor_first_screening():
    def it_finishes_peers_defers_only_contained_fines_and_keeps_real_survivors(synthetic_engine):
        from pytest_leela.engine import Engine

        target, calls, policy = synthetic_engine
        result = Engine(use_coverage=False, coarse_mode="screen").run([str(target)])
        assert len(result.deferred) == 2
        assert {m.point.lineno for m in result.deferred} == {2}
        assert len(result.survived) == 2
        assert all(is_coarse(m) for m, _ in calls[:4])
        assert any(not is_coarse(m) and m.point.lineno == 3 for m, _ in calls)
        assert not any(m in result.deferred for m, _ in calls)
        assert result.mutants_tested + len(result.deferred) + result.mutants_pruned == result.total_mutants
        assert not result.complete
        assert "INCOMPLETE" in format_terminal_report(result)
        data = json.loads(format_json_report(result))
        assert data["deferred"] == 2
        assert {m["status"] for m in data["deferred_mutants"]} == {"deferred"}
        assert _build_report_data(result)["summary"]["deferred"] == 2

    @pytest.mark.parametrize("surviving_kind", ["CoarseAssign", "Statement"])
    def it_requires_every_peer_to_be_killed_regardless_of_peer_order(synthetic_engine, monkeypatch, surviving_kind):
        from pytest_leela.engine import Engine

        target, calls, policy = synthetic_engine
        module = importlib.import_module("pytest_leela.engine")

        def run(mutant, *args, **kwargs):
            calls.append((mutant, kwargs["test_ids"]))
            survived = mutant.point.lineno == 1 and mutant.point.node_type == surviving_kind
            return MutantResult(
                mutant, not survived, 1, None if survived else "it_checks", 0.001,
            )

        monkeypatch.setattr(module, "run_tests_for_mutant", run)
        result = Engine(use_coverage=False, coarse_mode="screen").run([str(target)])
        peers = [r for r in result.results if is_coarse(r.mutant) and r.mutant.point.lineno == 1]
        assert len(peers) == 2
        assert {r.status for r in peers} == {"killed", "survived"}
        assert len(result.survived) == 1
        assert len(result.deferred) == 2
        assert not result.complete
        assert not any(m in result.deferred for m, _ in calls)
        assert any(not is_coarse(m) and m.point.lineno == 3 for m, _ in calls)

    def it_resumes_fines_after_tests_change_without_reusing_a_stale_decision(synthetic_engine):
        from pytest_leela.engine import Engine

        target, calls, policy = synthetic_engine
        engine = Engine(use_coverage=False, coarse_mode="screen")
        assert engine.run([str(target)], test_node_ids=["old::it_weak"]).deferred
        calls.clear()
        policy["status"] = "killed"
        result = engine.run([str(target)], test_node_ids=["new::it_strong"])
        assert not result.deferred
        assert result.complete
        assert all(ids == ["new::it_strong"] for _, ids in calls)
        assert any(not is_coarse(m) and m.point.lineno == 2 for m, _ in calls)
        assert result.mutants_tested == len(calls)

    @pytest.mark.parametrize("status,timeout", [("error", False), ("killed", True)])
    def it_holds_unresolved_coarse_gates_without_claiming_fine_kills(synthetic_engine, status, timeout):
        from pytest_leela.engine import Engine

        target, calls, policy = synthetic_engine
        policy.update(status=status, timeout=timeout)
        result = Engine(use_coverage=False, coarse_mode="screen").run([str(target)])
        assert len(result.deferred) == 2
        assert len(result.errors) == (2 if status == "error" else 0)
        assert not any(m in result.deferred for m, _ in calls)

    def it_retains_an_exhaustive_reference_and_leaves_defaults_unchanged(synthetic_engine):
        from pytest_leela.engine import Engine

        target, calls, policy = synthetic_engine
        reference = Engine(use_coverage=False, coarse_mode="exhaustive").run([str(target)])
        assert reference.complete
        assert not reference.deferred
        assert len(reference.survived) == 2
        calls.clear()
        ordinary = Engine(use_coverage=False).run([str(target)])
        assert ordinary.complete
        assert not any(is_coarse(m) for m, _ in calls)

    @pytest.mark.parametrize("mode", ["screen", "exhaustive"])
    def it_keeps_later_consumers_of_import_time_probes(synthetic_engine, mode):
        from pytest_leela.engine import Engine

        target, calls, _ = synthetic_engine
        selected = ["describe_x::it_imports", "describe_x::it_reads"]
        coverage = CoverageMap()
        coverage.add(str(target), 1, selected[0])
        Engine(coarse_mode=mode).run(
            [str(target)], pre_coverage_map=coverage, test_node_ids=selected
        )
        probes = [ids for mutant, ids in calls if is_coarse(mutant) and mutant.point.lineno == 1]
        assert probes == [selected, selected]

    def it_uses_coverage_from_all_lines_of_a_coarse_statement():
        from pytest_leela.engine import Engine

        mutant = _probes("x = (\n    1 + 2\n)")[0]
        coverage = CoverageMap()
        coverage.add("subject.py", 2, "describe_x::it_checks")
        assert Engine._tests_for(mutant, coverage, ["fallback"]) == ["describe_x::it_checks"]

    def it_rejects_sharding_before_running_any_work(synthetic_engine):
        from pytest_leela.engine import Engine
        from pytest_leela.shard import ShardError

        target, calls, policy = synthetic_engine
        with pytest.raises(ShardError, match="unsharded"):
            Engine(coarse_mode="screen").run([str(target)], shard=object())
        assert not calls

    def it_preserves_the_legacy_rhs_probe_when_a_diff_excludes_the_statement_header(synthetic_engine, monkeypatch):
        from pytest_leela.engine import Engine

        target, calls, policy = synthetic_engine
        module = importlib.import_module("pytest_leela.engine")
        monkeypatch.setattr(module, "changed_lines", lambda _: {str(target): {2}})
        result = Engine(
            use_coverage=False, coarse_mode="screen", enabled_categories=("assignment",),
        ).run([str(target)], diff_base="main")
        assert result.complete
        assert not result.deferred
        mutant, = [m for m, _ in calls]
        assert mutant.point.node_type == "Assign"
        assert mutant.point.lineno == 2

    def it_rejects_unknown_modes():
        from pytest_leela.engine import Engine

        with pytest.raises(ValueError, match="unknown coarse mode"):
            Engine(coarse_mode="typo")
