"""Read an actual pre-span snapshot, not keys minted by the code under test."""

from dataclasses import replace
import json
from pathlib import Path
import shutil

import pytest

from pytest_leela.ast_analysis import find_mutation_points
from pytest_leela.models import Mutant
from pytest_leela.order_hints import OrderHints, mutation_fingerprint

FIXTURE = Path(__file__).parent / "fixtures" / "legacy_order_hints"
LEGACY_ARITHMETIC_KEY = "724a3b8458a291dd47f31bb554e00e9d96a07c7d6f3f3946ed18adb7c8707810"


def describe_persisted_pre_span_order_hints():
    @pytest.fixture
    def snapshot(tmp_path):
        cache = tmp_path / "order-v2.json"
        shutil.copyfile(FIXTURE / "order-v2.json", cache)
        source = (FIXTURE / "subject.py").read_text()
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
        hints = OrderHints(cache, tmp_path)
        legacy_test = hints.entries[LEGACY_ARITHMETIC_KEY]
        arithmetic = [m for m in _mutants(source, tmp_path) if m.point.node_type == "BinOp"]
        assert len(arithmetic) == 2
        assert len({(m.point.lineno, m.point.col_offset) for m in arithmetic}) == 1
        keys = [mutation_fingerprint(m, source, tmp_path) for m in arithmetic]
        assert None not in keys
        assert len(set(keys)) == 2
        assert LEGACY_ARITHMETIC_KEY not in keys
        for key in keys:
            # Select the old killer so this cannot pass by filtering it out.
            assert hints.get(key, [legacy_test]) is None
        # Historical no-span identity really did conflate these two points.
        for mutant in arithmetic:
            legacy = replace(mutant, point=replace(mutant.point, end_lineno=None, end_col_offset=None))
            assert mutation_fingerprint(legacy, source, tmp_path) == LEGACY_ARITHMETIC_KEY

        selected = ["test_subject.py::describe_subject::it_kills_outer",
                    "test_subject.py::describe_subject::it_kills_inner"]
        for key, nodeid in zip(keys, selected):
            hints.record(key, nodeid)
        hints.save()
        reloaded = OrderHints(cache, tmp_path)
        assert [reloaded.get(key, selected) for key in keys] == selected
        persisted = json.loads((FIXTURE / "order-v2.json").read_text())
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
