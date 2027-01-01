"""Read pre-span snapshots minted by the frozen historical algorithm."""

from dataclasses import replace
import json
from pathlib import Path

import pytest

from tests.leela.fixtures.legacy_order_hints.fingerprint import (
    mutation_fingerprint as legacy_fingerprint,
)

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.order_hints import OrderHints, mutation_fingerprint

FIXTURE = Path(__file__).parent / "fixtures" / "legacy_order_hints"


def describe_persisted_pre_span_order_hints():
    @pytest.fixture
    def snapshot(tmp_path):
        cache = tmp_path / "order-v2.json"
        source = (FIXTURE / "subject.py").read_text()
        # Legacy ast.dump differs across supported Python versions. Generate
        # historical keys with the frozen algorithm, never the code under test.
        entries = {legacy_fingerprint(m, source, tmp_path):
                   f"test_subject.py::describe_subject::it_kills_{m.point.node_type.lower()}"
                   for m in _mutants(source, tmp_path)}
        assert len(entries) == 4  # The two historical Add sites conflate.
        cache.write_text(json.dumps({"version": 2, "hints": entries}))
        return cache, source

    def _mutants(source, root):
        points = find_mutation_points(source, str(root / "subject.py"), "subject")
        replacements = {"Compare": "GtE", "BoolOp": "Or", "BinOp": "Sub"}
        return [Mutant(p, replacements[p.node_type], i) for i, p in enumerate(points)
                if p.node_type in replacements]

    def it_preserves_exact_legacy_keys_for_unaffected_function_and_file_sites(snapshot, tmp_path):
        cache, source = snapshot
        before = cache.read_bytes()
        persisted = json.loads(before)
        hints = OrderHints(cache, tmp_path)
        unaffected = [m for m in _mutants(source, tmp_path) if m.point.node_type != "BinOp"]
        assert len(unaffected) == 3  # Includes the conservative module/file key.
        for mutant in unaffected:
            assert mutant.point.end_lineno is None
            assert mutant.point.end_col_offset is None
            key = mutation_fingerprint(mutant, source, tmp_path)
            assert key in persisted["hints"]
            selected = [persisted["hints"][key]]
            assert hints.get(key, selected) == selected[0]
            assert hints.get(key, ["test_subject.py::it_other"]) is None
        assert cache.read_bytes() == before
        hints.save()
        assert json.loads(cache.read_bytes()) == persisted

    @pytest.mark.parametrize("prefix", ["", "# unrelated preceding edit\n\n"])
    def it_never_reuses_a_conflated_legacy_hint_for_either_arithmetic_site(snapshot, tmp_path, prefix):
        cache, original = snapshot
        source = prefix + original
        persisted = json.loads(cache.read_text())
        hints = OrderHints(cache, tmp_path)
        legacy_key = next(key for key, nodeid in hints.entries.items()
                          if nodeid.endswith("it_kills_binop"))
        legacy_test = hints.entries[legacy_key]
        arithmetic = [m for m in _mutants(source, tmp_path) if m.point.node_type == "BinOp"]
        assert len(arithmetic) == 2
        assert len({(m.point.lineno, m.point.col_offset) for m in arithmetic}) == 1
        keys = [mutation_fingerprint(m, source, tmp_path) for m in arithmetic]
        assert None not in keys
        assert len(set(keys)) == 2
        assert legacy_key not in keys
        for key in keys:
            # Select the old killer so this cannot pass by filtering it out.
            assert hints.get(key, [legacy_test]) is None
        # Historical no-span identity really did conflate these two points.
        for mutant in arithmetic:
            legacy = replace(mutant, point=replace(mutant.point, end_lineno=None, end_col_offset=None))
            assert mutation_fingerprint(legacy, source, tmp_path) == legacy_key

        selected = ["test_subject.py::describe_subject::it_kills_outer",
                    "test_subject.py::describe_subject::it_kills_inner"]
        for key, nodeid in zip(keys, selected):
            hints.record(key, nodeid)
        hints.save()
        reloaded = OrderHints(cache, tmp_path)
        assert [reloaded.get(key, selected) for key in keys] == selected
        assert all(reloaded.entries[key] == value for key, value in persisted["hints"].items())

    def it_retains_unaffected_function_hints_after_preceding_sibling_edits(snapshot, tmp_path):
        cache, source = snapshot
        hints = OrderHints(cache, tmp_path)
        edited = "def sibling():\n    return 42\n\n" + source
        unaffected = [m for m in _mutants(edited, tmp_path)
                      if m.point.node_type != "BinOp" and m.point.lineno > 5]
        assert len(unaffected) == 2
        for mutant in unaffected:
            key = mutation_fingerprint(mutant, edited, tmp_path)
            assert hints.get(key, list(hints.entries.values())) == hints.entries[key]


def describe_partial_span_fingerprints():
    @pytest.mark.parametrize("end_line,end_column", [(None, 31), (3, None)])
    def it_encodes_either_available_end_coordinate_without_reusing_legacy_identity(
        tmp_path, monkeypatch, end_line, end_column,
    ):
        from tests.leela.fixtures.legacy_order_hints import fingerprint as historical

        source = "def compute(a, b):\n    return (a\n            + b)\n"
        point = next(p for p in find_mutation_points(source, str(tmp_path / "subject.py"),
                                                     "subject") if p.node_type == "BinOp")
        mutant = Mutant(replace(point, end_lineno=end_line, end_col_offset=end_column), "Sub", 0)
        payloads = []
        digest = historical._digest

        def capture(payload):
            payloads.append(payload)
            return digest(payload)

        with monkeypatch.context() as patch:
            patch.setattr(historical, "_digest", capture)
            legacy_key = historical.mutation_fingerprint(mutant, source, tmp_path)
        expected = digest([*payloads[-1],
                           None if end_line is None else end_line - point.lineno,
                           end_column])
        key = mutation_fingerprint(mutant, source, tmp_path)
        assert key == expected
        assert key != legacy_key

        # End lines are relative even for a partial, multi-line span.
        prefix = "# unrelated preceding edit\n\n"
        shifted = replace(mutant, point=replace(
            mutant.point, lineno=point.lineno + 2,
            end_lineno=None if end_line is None else end_line + 2,
        ))
        assert mutation_fingerprint(shifted, prefix + source, tmp_path) == key
